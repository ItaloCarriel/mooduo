"""PDV varejo: o aplicativo do caixa. A sessão é do terminal, não do operador.

Rotas de tela e de ação. Toda ação grava na transação do pedido (o serviço decide o que pode).
Erro de regra vira aviso na tela, em português; nada fica pela metade.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ..clock import now as agora

from ..addons.mooduo_pos_retail import models as _varejo  # noqa: F401  registra o ponto de estoque no caixa
from ..addons.mooduo_pos_retail import servico as S
from ..orm import Filter

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _num(texto, padrao="0") -> Decimal:
    """Número digitado no caixa: aceita vírgula ou ponto. Vazio vale o padrão."""
    s = str(texto if texto not in (None, "") else padrao).strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or padrao)
    except InvalidOperation:
        raise ValueError(f"Valor inválido: {texto}. Use números, como 2,5 ou 19,90.") from None


def _dinheiro(texto: str) -> Decimal:
    s = (texto or "0").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or "0").quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError("Fundo de troco: use um valor como 150,00.") from None


def _abrir(env, caixa, valor, usuario_id) -> None:
    sessao = env["fin.sessao_caixa"].create({
        "caixa_id": caixa.id, "fundo_troco": valor, "aberta_por": usuario_id})
    env["fin.movimento_caixa"].create({
        "sessao_id": sessao.id, "tipo": "abertura", "valor": valor, "usuario_id": usuario_id})


def _ponto(env):
    if "estoque.ponto" not in env:
        return None
    return (env["estoque.ponto"].search(Filter.and_(Filter.eq("padrao", True), Filter.eq("ativo", True)), limit=1)
            or env["estoque.ponto"].search(Filter.eq("ativo", True), limit=1))


def _caixas(env) -> list[dict]:
    abertas = {s.caixa_id: s for s in env["fin.sessao_caixa"].search(Filter.eq("estado", "aberta"))}
    linhas = []
    for c in env["fin.caixa"].search(Filter.eq("ativo", True), order="codigo, nome"):
        s = abertas.get(c.id)
        linhas.append({
            "id": str(c.id), "codigo": c.codigo, "nome": c.nome,
            "aberta": s is not None,
            "fundo": s.fundo_troco if s else None,
            "balanca": bool(c.balanca_ativa), "balanca_protocolo": c.balanca_protocolo or "manual",
            "balanca_porta": c.balanca_porta or "", "balanca_velocidade": c.balanca_velocidade or 9600,
            "impressora": c.impressora or "",
        })
    return linhas


def _identidade_visual(env) -> dict:
    """Cores e logo do layout de documentos da empresa (o mesmo que o relatório usa)."""
    from ..addons.mooduo_settings.relatorio import layout_efetivo

    lay = layout_efetivo(env)
    return {"cor_primaria": lay["cor_primaria"], "cor_secundaria": lay["cor_secundaria"],
            "tinta": lay["tinta"], "logo": lay["empresa"]["logo"], "nome": lay["empresa"]["nome"]}


# ---------------------------------------------------------------- um caixa, um computador por vez
DISPOSITIVO_COOKIE = "pdv_dispositivo"
VALIDADE_DO_USO = timedelta(seconds=90)   # a tela do caixa envia presença a cada 30 s e renova o uso


def _dispositivo_de(request) -> str:
    """Identificador deste computador (cookie). Sem cookie, é outro computador."""
    return request.cookies.get(DISPOSITIVO_COOKIE) or str(uuid.uuid4())


def _com_dispositivo(resposta, dispositivo: str):
    resposta.set_cookie(DISPOSITIVO_COOKIE, dispositivo, max_age=31536000, samesite="lax", path="/")
    return resposta


def _em_uso_por_outro(caixa, dispositivo: str) -> str | None:
    """Quem está com o caixa aberto em outro computador agora, ou None."""
    ate = caixa.em_uso_ate
    if caixa.em_uso_dispositivo and caixa.em_uso_dispositivo != dispositivo and ate and ate > agora():
        return caixa.em_uso_operador or "outro computador"
    return None


def _reivindicar(caixa, dispositivo: str, operador: str) -> None:
    caixa.write({"em_uso_dispositivo": dispositivo, "em_uso_operador": operador,
                 "em_uso_ate": agora() + VALIDADE_DO_USO})


def _caixa_da_volta(volta) -> str | None:
    """Caixa de uma ação quando a volta é a tela do caixa (/pdv/caixa/{id})."""
    if isinstance(volta, str) and volta.startswith("/pdv/caixa/"):
        return volta.split("/")[3]
    return None


def _operador(ctx) -> str:
    return ctx["user"].get("nome") or ctx["user"].get("login") or ""


def _sem_empresa(request, ctx):
    return not ctx.get("company_id")


def _aviso(request, toast, msg: str, tipo: str = "error") -> None:
    toast(request, tipo, msg)


def _acao(request, fn, sucesso: str | None, volta: str):
    """Roda a ação do serviço; regra recusada vira aviso e volta para a tela."""
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    if _sem_empresa(request, ctx):
        toast(request, "error", "Escolha a loja no topo. O caixa vende por uma empresa.")
        return RedirectResponse("/pdv", status_code=303)
    caixa_id = _caixa_da_volta(volta)
    if caixa_id:
        with env_of(ctx) as env:
            caixa = env["fin.caixa"].browse([_uuid(caixa_id)])
            outro = _em_uso_por_outro(caixa, _dispositivo_de(request)) if caixa else None
        if outro:
            toast(request, "error", f"Caixa em uso por {outro} em outro computador. Feche lá para operar aqui.")
            return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            resultado = fn(env, ctx)
        if sucesso:
            toast(request, "success", sucesso(resultado) if callable(sucesso) else sucesso)
        return RedirectResponse(volta(resultado) if callable(volta) else volta, status_code=303)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(volta(None) if callable(volta) else volta, status_code=303)


def _uuid(valor: str):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError):
        raise ValueError("Registro inválido.") from None


# ---------------------------------------------------------------- abertura de caixa (etapa 1)
@router.get("/pdv", response_class=HTMLResponse)
def pdv(request: Request):
    env_of, _erro, load_context, render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return render(request, "pdv.html", ctx, caixas=[], sem_empresa=True)
    with env_of(ctx) as env:
        caixas = _caixas(env)
    return render(request, "pdv.html", ctx, caixas=caixas, sem_empresa=False)


@router.post("/pdv/caixa")
def criar_caixa(request: Request, codigo: str = Form("CX01"), nome: str = Form("Caixa 1"), fundo: str = Form("0")):
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        toast(request, "error", "Escolha a loja no topo. O caixa vende por uma empresa.")
        return RedirectResponse("/pdv", status_code=303)
    try:
        valor = _dinheiro(fundo)
        with env_of(ctx) as env:
            vals = {"codigo": codigo.strip() or "CX01", "nome": nome.strip() or "Caixa 1"}
            ponto = _ponto(env)
            if ponto and "ponto_estoque_id" in env["fin.caixa"]._fields:
                vals["ponto_estoque_id"] = ponto.id
            caixa = env["fin.caixa"].create(vals)
            _abrir(env, caixa, valor, ctx["user"]["id"])
            nome = caixa.nome
        toast(request, "success", f"{nome} aberto com fundo de R$ {valor}.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
    return RedirectResponse("/pdv", status_code=303)


@router.post("/pdv/caixa/{caixa_id}/balanca")
def configurar_balanca(request: Request, caixa_id: str, balanca: str = Form(""), protocolo: str = Form("manual"),
                       porta: str = Form(""), velocidade: str = Form("9600")):
    from ..addons.mooduo_pos_base.models import PROTOCOLOS_BALANCA

    def fn(env, ctx):
        caixa = env["fin.caixa"].browse([_uuid(caixa_id)])
        if not caixa:
            raise ValueError("Este caixa não existe nesta loja.")
        if protocolo not in [p for p, _rotulo in PROTOCOLOS_BALANCA]:
            raise ValueError("Protocolo de balança desconhecido.")
        ligada = balanca in ("1", "on", "true")
        if ligada and protocolo in ("manual", "") :
            raise ValueError("Escolha o protocolo da balança (Toledo, Filizola, Urano ou etiqueta).")
        caixa.write({"balanca_ativa": ligada, "balanca_protocolo": protocolo,
                     "balanca_porta": porta.strip() or None, "balanca_velocidade": velocidade})
        return caixa
    return _acao(request, fn, "Balança do caixa salva.", "/pdv")


@router.post("/pdv/caixa/{caixa_id}/impressora")
def configurar_impressora(request: Request, caixa_id: str, impressora: str = Form("")):
    def fn(env, ctx):
        caixa = env["fin.caixa"].browse([_uuid(caixa_id)])
        if not caixa:
            raise ValueError("Este caixa não existe nesta loja.")
        nome = impressora.strip()
        if len(nome) > 120:
            raise ValueError("Nome da impressora muito grande.")
        caixa.write({"impressora": nome or None})
        return caixa
    return _acao(request, fn, "Impressora do caixa salva.", "/pdv")


@router.post("/pdv/abrir")
def abrir(request: Request, caixa_id: str = Form(...), fundo: str = Form("0")):
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        toast(request, "error", "Escolha a loja no topo. O caixa vende por uma empresa.")
        return RedirectResponse("/pdv", status_code=303)
    try:
        valor = _dinheiro(fundo)
        with env_of(ctx) as env:
            caixa = env["fin.caixa"].browse([caixa_id])
            if not caixa:
                raise ValueError("Este caixa não existe nesta loja.")
            _abrir(env, caixa, valor, ctx["user"]["id"])
            nome = caixa.nome
        toast(request, "success", f"{nome} aberto. O fundo de troco é R$ {valor}.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
    return RedirectResponse("/pdv", status_code=303)


# ---------------------------------------------------------------- tela do caixa aberto (etapa 3 e 4)
def _produtos_busca(env, q: str) -> list[dict]:
    t = (q or "").strip()
    if not t:
        return []
    dom = Filter.and_(Filter.eq("inativo", False), Filter.or_(
        Filter.ilike("nome", t), Filter.eq("gtin", t), Filter.eq("sku", t.upper())))
    return [{"id": str(p.id), "nome": p.nome, "sku": p.sku, "uom": p.uom or "un",
             "preco": p.preco_base, "pesado": (p.uom or "un") in ("kg", "g", "ton")}
            for p in env["core.produto"].search(dom, order="nome", limit=20)]


def _clientes_busca(env, q: str) -> list[dict]:
    from ..addons.mooduo_clientes.models import buscar_pessoas

    t = (q or "").strip()
    if not t:
        return []
    return [{"id": str(p.id), "nome": p.nome} for p in buscar_pessoas(env, t, limit=10)]


def _itens_da_venda(env, venda) -> list[dict]:
    linhas = []
    for i in env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), order="sequencia, id", limit=500):
        linhas.append({"id": str(i.id), "descricao": i.descricao, "codigo": i.codigo or "",
                       "quantidade": i.quantidade, "uom": i.uom or "un", "pesado": i.pesado,
                       "preco": i.preco_unitario, "desconto": i.desconto, "subtotal": i.subtotal,
                       "origem": i.origem_quantidade})
    return linhas


@router.get("/pdv/caixa/{caixa_id}", response_class=HTMLResponse)
def caixa(request: Request, caixa_id: str, q: str = "", cliente: str = "", tela: str = "venda"):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    if _sem_empresa(request, ctx):
        return RedirectResponse("/pdv", status_code=303)
    dispositivo = _dispositivo_de(request)
    try:
        with env_of(ctx) as env:
            c = env["fin.caixa"].browse([_uuid(caixa_id)])
            if not c:
                raise ValueError("Este caixa não existe nesta loja.")
            outro = _em_uso_por_outro(c, dispositivo)
            if outro:
                return _com_dispositivo(render(request, "pdv_em_uso.html", ctx, caixa=c.nome, codigo=c.codigo,
                                               operador=outro, caixa_id=str(c.id)), dispositivo)
            sessao = env["fin.sessao_caixa"].search(
                Filter.and_(Filter.eq("caixa_id", c.id), Filter.eq("estado", "aberta")), limit=1)
            if not sessao:
                raise ValueError("Este caixa está fechado. Abra o caixa para vender.")
            venda = S.venda_do_caixa(env, c.id, ctx["user"]["id"])
            suspensas = env["pos.venda"].search(
                Filter.and_(Filter.eq("caixa_id", c.id), Filter.eq("estado", "suspensa")), order="suspensa_em", limit=50)
            dados = {
                "caixa": {"id": str(c.id), "codigo": c.codigo, "nome": c.nome,
                          "balanca": bool(c.balanca_ativa), "protocolo": c.balanca_protocolo},
                "venda": {"id": str(venda.id), "cliente_nome": venda.cliente_nome or "",
                          "cliente_id": str(venda.cliente_id) if venda.cliente_id else "",
                          "desconto_tipo": venda.desconto_tipo or "nenhum",
                          "desconto_percentual": venda.desconto_percentual or 0,
                          "desconto_valor": venda.desconto_valor or 0},
                "itens": _itens_da_venda(env, venda),
                "totais": S.totais(env, venda.id) if env["pos.venda_item"].search_count(Filter.eq("venda_id", venda.id)) else None,
                "produtos": _produtos_busca(env, q),
                "clientes": _clientes_busca(env, cliente),
                "formas": [{"id": str(f.id), "nome": f.nome, "tipo": f.tipo} for f in
                           env["pgto.forma"].search(Filter.eq("ativo", True), order="nome", limit=50)],
                "suspensas": [{"id": str(s.id), "total": S.totais(env, s.id)["total_liquido"]} for s in suspensas],
                "pode_cancelar": S.pode(env, "pode_cancelar"),
                "pode_desconto": S.pode(env, "pode_autorizar_desconto"),
                "limite_desconto": S._limite_desconto(env),
                "fundo": sessao.fundo_troco,
                "sessao_id": str(sessao.id),
                "usuario_id": str(ctx["user"]["id"]),
                "operador": ctx["user"].get("nome") or ctx["user"].get("login") or "",
                "empresa": next((c["nome"] for c in ctx.get("companies", []) if str(c["id"]) == str(ctx.get("company_id"))), ""),
                "identidade": _identidade_visual(env),
            }
            _reivindicar(c, dispositivo, _operador(ctx))
        return _com_dispositivo(render(request, "pdv_caixa.html", ctx, d=dados, q=q, cliente_q=cliente, tela=tela),
                                dispositivo)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse("/pdv", status_code=303)


@router.post("/pdv/caixa/{caixa_id}/presenca")
def presenca(request: Request, caixa_id: str):
    """A tela do caixa avisa que continua aberta: renova o uso. Outro computador recebe 409."""
    env_of, _erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    dispositivo = _dispositivo_de(request)
    with env_of(ctx) as env:
        c = env["fin.caixa"].browse([_uuid(caixa_id)])
        if not c:
            return JSONResponse({"ok": False}, status_code=404)
        if _em_uso_por_outro(c, dispositivo):
            return JSONResponse({"ok": False, "em_uso": True}, status_code=409)
        _reivindicar(c, dispositivo, _operador(ctx))
    return JSONResponse({"ok": True})


@router.post("/pdv/caixa/{caixa_id}/liberar")
def liberar(request: Request, caixa_id: str):
    """Ao sair da tela do caixa, libera o caixa para outro computador (se ele for o dono)."""
    env_of, _erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    dispositivo = _dispositivo_de(request)
    with env_of(ctx) as env:
        c = env["fin.caixa"].browse([_uuid(caixa_id)])
        if c and c.em_uso_dispositivo == dispositivo:
            c.write({"em_uso_dispositivo": None, "em_uso_operador": None, "em_uso_ate": None})
    return Response(status_code=204)


@router.post("/pdv/caixa/{caixa_id}/item")
async def incluir_item(request: Request, caixa_id: str):
    form = await request.form()

    def fn(env, ctx):
        venda = S.venda_do_caixa(env, _uuid(caixa_id), ctx["user"]["id"])
        caixa_rec = env["fin.caixa"].browse([_uuid(caixa_id)])
        origem = "digitada"
        leitura = (form.get("leitura") or "").strip() or None
        if leitura and caixa_rec.balanca_ativa:
            origem = "etiqueta" if caixa_rec.balanca_protocolo == "etiqueta" else "balanca"
        item = S.incluir_item(env, venda.id, _uuid(form.get("produto_id")), _num(form.get("quantidade"), "1"),
                              origem=origem, leitura=leitura, estavel=bool(form.get("estavel")))
        return item

    return _acao(request, fn, None, f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/item/{item_id}/quantidade")
async def quantidade_item(request: Request, item_id: str, caixa_id: str = Form(...), quantidade: str = Form(...)):
    return _acao(request, lambda env, ctx: S.alterar_quantidade(env, _uuid(item_id), _num(quantidade)), None,
                 f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/item/{item_id}/tirar")
def tirar_item(request: Request, item_id: str, caixa_id: str = Form(...)):
    return _acao(request, lambda env, ctx: S.tirar_item(env, _uuid(item_id)), "Item retirado da venda.",
                 f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/item/{item_id}/desconto")
def desconto_item(request: Request, item_id: str, caixa_id: str = Form(...), tipo: str = Form("percentual"),
                  valor: str = Form("0")):
    def fn(env, ctx):
        v = _num(valor)
        if tipo == "percentual":
            return S.desconto_item(env, _uuid(item_id), "percentual", v, 0)
        return S.desconto_item(env, _uuid(item_id), "valor", 0, v)
    return _acao(request, fn, "Desconto aplicado no item.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/desconto")
def desconto_venda(request: Request, caixa_id: str, tipo: str = Form("percentual"), valor: str = Form("0")):
    def fn(env, ctx):
        venda = S.venda_do_caixa(env, _uuid(caixa_id), ctx["user"]["id"])
        v = _num(valor)
        if tipo == "percentual":
            return S.desconto_venda(env, venda.id, "percentual", v, 0)
        return S.desconto_venda(env, venda.id, "valor", 0, v)
    return _acao(request, fn, "Desconto aplicado na venda.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/cliente")
def cliente_venda(request: Request, caixa_id: str, cliente_id: str = Form(""), documento: str = Form("")):
    def fn(env, ctx):
        venda = S.venda_do_caixa(env, _uuid(caixa_id), ctx["user"]["id"])
        return S.definir_cliente(env, venda.id, _uuid(cliente_id) if cliente_id else None, documento or None)
    return _acao(request, fn, "Cliente na venda.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/suspender")
def suspender(request: Request, caixa_id: str):
    def fn(env, ctx):
        venda = S.venda_do_caixa(env, _uuid(caixa_id), ctx["user"]["id"])
        return S.suspender(env, venda.id)
    return _acao(request, fn, "Venda suspensa. Ela fica na lista para retomar.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/venda/{venda_id}/retomar")
def retomar(request: Request, venda_id: str, caixa_id: str = Form(...)):
    return _acao(request, lambda env, ctx: S.retomar(env, _uuid(venda_id)), "Venda retomada.",
                 f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/descartar")
def descartar(request: Request, caixa_id: str):
    def fn(env, ctx):
        venda = S.venda_do_caixa(env, _uuid(caixa_id), ctx["user"]["id"])
        return S.descartar(env, venda.id)
    return _acao(request, fn, "Venda descartada.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/finalizar")
async def finalizar(request: Request, caixa_id: str):
    form = await request.form()
    pagamentos = []
    for i in range(1, 5):
        forma = (form.get(f"forma_{i}") or "").strip()
        valor = (form.get(f"valor_{i}") or "").strip()
        if not forma and not valor:
            continue
        pagamentos.append({"forma_id": _uuid(forma) if forma else None, "valor": _num(valor),
                           "valor_recebido": _num(form.get(f"recebido_{i}") or valor)})

    def fn(env, ctx):
        outro = _em_uso_por_outro(env["fin.caixa"].browse([_uuid(caixa_id)]), _dispositivo_de(request))
        if outro:
            raise ValueError(f"Caixa em uso por {outro} em outro computador. Feche lá para finalizar aqui.")
        venda = env["pos.venda"].search(Filter.and_(Filter.eq("caixa_id", _uuid(caixa_id)),
                                                    Filter.eq("estado", "rascunho")), limit=1)
        if not venda:
            raise ValueError("Não há venda em andamento neste caixa.")
        return S.finalizar(env, venda.id, pagamentos, vencimento=None)

    def ok(r):
        return f"Venda {r['numero']} finalizada. Total R$ {r['total']}" + (
            f", troco R$ {r['troco']}." if r["troco"] else ".")

    return _acao(request, fn, ok, lambda r: f"/pdv/venda/{r['venda_id']}/cupom?imprimir=1" if r else f"/pdv/caixa/{caixa_id}")


@router.get("/pdv/venda/{venda_id}/cupom", response_class=HTMLResponse)
def cupom(request: Request, venda_id: str):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            venda = env["pos.venda"].browse([_uuid(venda_id)])
            if not venda:
                raise ValueError("Esta venda não existe nesta loja.")
            itens = _itens_da_venda(env, venda)
            pags = [{"forma": env["pgto.forma"].browse([p.forma_id]).nome, "valor": p.valor,
                       "recebido": p.valor_recebido, "troco": p.troco}
                      for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=20)]
            dados = {"numero": venda.numero, "estado": venda.estado, "itens": itens, "pagamentos": pags,
                     "total": venda.total_liquido, "bruto": venda.total_bruto, "desconto": venda.desconto,
                     "cliente": venda.cliente_nome or "", "documento": venda.cliente_documento or "",
                     "paga_em": venda.paga_em, "caixa": env["fin.caixa"].browse([venda.caixa_id]).nome,
                     "impressora": env["fin.caixa"].browse([venda.caixa_id]).impressora or "",
                     "caixa_id": str(venda.caixa_id), "venda_id": str(venda.id),
                     "pode_cancelar": S.pode(env, "pode_cancelar")}
        return render(request, "pdv_cupom.html", ctx, v=dados)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse("/pdv", status_code=303)


@router.post("/pdv/venda/{venda_id}/cancelar")
def cancelar(request: Request, venda_id: str, caixa_id: str = Form(...), justificativa: str = Form("")):
    return _acao(request, lambda env, ctx: S.cancelar(env, _uuid(venda_id), justificativa),
                 "Venda cancelada e estornada.", f"/pdv/caixa/{caixa_id}")


# ---------------------------------------------------------------- caixa: sangria, suprimento, fechamento
@router.post("/pdv/caixa/{caixa_id}/sangria")
def sangria(request: Request, caixa_id: str, valor: str = Form(...), motivo: str = Form("")):
    def fn(env, ctx):
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        return S.sangria(env, sessao.id, _num(valor), motivo, ctx["user"]["id"])
    return _acao(request, fn, "Sangria registrada.", f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/suprimento")
def suprimento(request: Request, caixa_id: str, valor: str = Form(...), motivo: str = Form("")):
    def fn(env, ctx):
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        return S.suprimento(env, sessao.id, _num(valor), motivo, ctx["user"]["id"])
    return _acao(request, fn, "Suprimento registrado.", f"/pdv/caixa/{caixa_id}")


@router.get("/pdv/caixa/{caixa_id}/fechamento", response_class=HTMLResponse)
def fechamento(request: Request, caixa_id: str):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
            linhas = S.previa_fechamento(env, sessao.id)
            formas = [{"id": str(f.id), "nome": f.nome} for f in
                      env["pgto.forma"].search(Filter.eq("ativo", True), order="nome", limit=50)]
            caixa_nome = env["fin.caixa"].browse([_uuid(caixa_id)]).nome
        ja = [str(l["forma_id"]) for l in linhas]
        return render(request, "pdv_fechamento.html", ctx, linhas=linhas, formas=formas, ja=ja, caixa_id=caixa_id,
                      caixa_nome=caixa_nome)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(f"/pdv/caixa/{caixa_id}", status_code=303)


@router.post("/pdv/caixa/{caixa_id}/fechar")
async def fechar(request: Request, caixa_id: str):
    form = await request.form()
    contagens = {}
    for k, v in form.multi_items():
        if k.startswith("contado_"):
            contagens[_uuid(k[len("contado_"):])] = _num(v)

    def fn(env, ctx):
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        return S.fechar_sessao(env, sessao.id, contagens, ctx["user"]["id"])

    def ok(linhas):
        diferenca = sum((l["diferenca"] for l in linhas), Decimal("0"))
        return f"Caixa fechado. Diferença total R$ {diferenca}."

    return _acao(request, fn, ok, "/pdv")


# ---------------------------------------------------------------- offline: service worker e envio das vendas
_SERVICE_WORKER = """
const VERSAO = 'mooduo-pdv-v1';
const CASCA = ['/static/mooduo.css', '/static/apple.css', '/static/tokens.css', '/static/mooduo.js', '/static/pdv_caixa.css', '/static/pdv_offline.js'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSAO).then((c) => c.addAll(CASCA)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSAO).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((resp) => {
      const copia = resp.clone();
      caches.open(VERSAO).then((c) => c.put(req, copia));
      return resp;
    })));
    return;
  }
  if (url.pathname.startsWith('/pdv/caixa/')) {
    e.respondWith(fetch(req).then((resp) => {
      const copia = resp.clone();
      caches.open(VERSAO).then((c) => c.put(req, copia));
      return resp;
    }).catch(() => caches.match(req)));
  }
});
"""


@router.api_route("/pdv/sw.js", methods=["GET", "HEAD"])  # HEAD: navegador/proxy checa o SW
def service_worker():
    from fastapi.responses import Response

    return Response(_SERVICE_WORKER, media_type="application/javascript",
                    headers={"Service-Worker-Allowed": "/pdv/", "Cache-Control": "no-cache"})


@router.post("/pdv/api/sincronizar")
async def sincronizar(request: Request):
    """Recebe as vendas feitas sem conexão. Cada venda é gravada na própria transação; uma recusada não para as outras."""
    from fastapi.responses import JSONResponse

    env_of, erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return JSONResponse({"erro": "Escolha a loja no topo."}, status_code=422)
    corpo = await request.json()
    resultados = []
    for venda in (corpo.get("vendas") or [])[:200]:
        venda["usuario_id"] = str(ctx["user"]["id"])
        try:
            with env_of(ctx) as env:
                r = S.sincronizar_venda(env, venda)
            resultados.append({"uuid": r["uuid"], "ok": True, "numero": r["numero"], "duplicada": r["duplicada"]})
        except Exception as exc:  # noqa: BLE001
            if _transitorio(exc):           # disputa passageira no banco: o navegador tenta de novo, sem poluir os logs
                resultados.append({"uuid": venda.get("uuid"), "ok": False, "tentar_depois": True,
                                   "erro": "Servidor ocupado. A venda será enviada na próxima tentativa."})
                continue
            resultados.append({"uuid": venda.get("uuid"), "ok": False, "erro": erro(exc), "tentar_depois": False})
    return {"resultados": resultados}


def _transitorio(exc: BaseException) -> bool:
    """Falhas que passam sozinhas (trava, conflito de serialização, deadlock): não são erro da venda."""
    from psycopg import errors as pgerr

    return isinstance(exc, (pgerr.LockNotAvailable, pgerr.SerializationFailure, pgerr.DeadlockDetected))
