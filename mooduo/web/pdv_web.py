"""PDV varejo: o aplicativo do caixa. A sessão é do terminal, não do operador.

Rotas de tela e de ação. Toda ação grava na transação do pedido (o serviço decide o que pode).
Erro de regra vira aviso na tela, em português; nada fica pela metade.
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..addons.mooduo_pos_retail import models as _varejo  # noqa: F401  registra o ponto de estoque no caixa
from ..addons.mooduo_pos_base import identidade as T
from ..addons.mooduo_pos_retail import servico as S
from ..addons.mooduo_pos_retail import promocoes as P
from ..addons.mooduo_pos_base import terminal as _T
from ..orm import Filter
from . import pdv_terminal as _terminal

# cada computador abre só o caixa vinculado a ele (pdv_terminal.guarda)
router = APIRouter(dependencies=[Depends(_terminal.guarda)])


def _brl(valor) -> str:
    """Valor em reais nas mensagens ao operador: R$ 1.234,50 (e não R$ 1234.50)."""
    from .app import brl

    return brl(valor)


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _num(texto, padrao="0") -> Decimal:
    """Número digitado no caixa: aceita vírgula ou ponto. Vazio vale o padrão."""
    s = str(texto if texto not in (None, "") else padrao).strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        numero = Decimal(s or padrao)
    except InvalidOperation:
        numero = None
    if numero is None or not numero.is_finite():     # "NaN"/"Infinity" passam no Decimal, mas não são valor
        raise ValueError(f"Valor inválido: {texto}. Use números, como 2,5 ou 19,90.") from None
    return numero


def _dinheiro(texto: str) -> Decimal:
    s = (texto or "0").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or "0").quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError("Fundo de troco: use um valor como 150,00.") from None


def _abrir(env, caixa, valor, usuario_id):
    from ..addons.mooduo_pos_base import caixa as C

    return C.abrir(env, caixa.id, valor, usuario_id)


def _ponto(env):
    if "estoque.ponto" not in env:
        return None
    return (env["estoque.ponto"].search(Filter.and_(Filter.eq("padrao", True), Filter.eq("ativo", True)), limit=1)
            or env["estoque.ponto"].search(Filter.eq("ativo", True), limit=1))


def _caixas(env) -> list[dict]:
    abertas = {s.caixa_id: s for s in env["fin.sessao_caixa"].search(Filter.eq("estado", "aberta"))}
    linhas = []
    from ..addons.mooduo_pos_base import caixa as C

    for c in env["fin.caixa"].search(Filter.eq("ativo", True), order="codigo, nome"):
        if not C.capacidades(c)["vende"]:
            continue                          # caixa de recebimento/comandas abre em PDV › Controle de caixa
        s = abertas.get(c.id)
        pc = env["pos.terminal"].browse([c.terminal_id]) if getattr(c, "terminal_id", None) else None
        linhas.append({
            "computador": (pc.nome if pc else None) or c.nome_computador or "",
            "id": str(c.id), "codigo": c.codigo, "nome": c.nome, "numero": c.numero, "serie": c.serie_nfce,
            "aberta": s is not None,
            "fundo": s.fundo_troco if s else None,
            "balanca": bool(c.balanca_ativa), "balanca_protocolo": c.balanca_protocolo or "manual",
            "balanca_porta": c.balanca_porta or "", "balanca_velocidade": c.balanca_velocidade or 9600,
            "nome_computador": c.nome_computador or "", "ip_local": c.ip_local or "", "mac": c.mac or "",
            "identificador_dispositivo": c.identificador_dispositivo or "",
            "identificador_terminal": c.identificador_terminal or "",
        })
    return linhas


def _identidade_visual(env) -> dict:
    """Cores e logo do layout de documentos da empresa (o mesmo que o relatório usa)."""
    from ..addons.mooduo_settings.relatorio import layout_efetivo

    lay = layout_efetivo(env)
    return {"cor_primaria": lay["cor_primaria"], "cor_secundaria": lay["cor_secundaria"],
            "tinta": lay["tinta"], "logo": lay["empresa"]["logo"], "nome": lay["empresa"]["nome"]}


def _sem_empresa(request, ctx):
    return not ctx.get("company_id")


def _aviso(request, toast, msg: str, tipo: str = "error") -> None:
    toast(request, tipo, msg)


AJAX_CABECALHO = "x-pdv-ajax"


def _ajax(request: Request) -> bool:
    """A tela do caixa envia as ações sem recarregar a página (o cupom atualiza na hora e a tela cheia fica)."""
    return request.headers.get(AJAX_CABECALHO) == "1"


def _resposta_ajax(ok: bool, aviso: str | None, tipo: str, url: str | None = None) -> JSONResponse:
    corpo = {"ok": ok, "aviso": aviso or "", "tipo": tipo}
    if url:
        corpo["url"] = url              # para onde a tela vai depois (ex.: finalizar -> cupom, que emite a NFC-e)
    return JSONResponse(corpo)


def _avisos_estoque(env) -> str | None:
    """Aviso de saldo (modo "Permitir e avisar") para o operador ver junto com a ação; sem aviso, nada aparece."""
    return " ".join(getattr(env, "avisos_estoque", [])) or None


def _acao(request, fn, sucesso: str | None, volta: str):
    """Roda a ação do serviço; regra recusada vira aviso e volta para a tela."""
    env_of, erro, load_context, _render, toast = _web()
    ajax = _ajax(request)
    ctx = load_context(request)
    if _sem_empresa(request, ctx):
        aviso = "Escolha a loja no topo. O caixa vende por uma empresa."
        if ajax:
            return _resposta_ajax(False, aviso, "error")
        toast(request, "error", aviso)
        return RedirectResponse("/pdv", status_code=303)
    try:
        with env_of(ctx) as env:
            resultado = fn(env, ctx)
        aviso = (sucesso(resultado) if callable(sucesso) else sucesso) if sucesso else None
        if ajax:
            return _resposta_ajax(True, aviso, "success", volta(resultado) if callable(volta) else None)
        if aviso:
            toast(request, "success", aviso)
        return RedirectResponse(volta(resultado) if callable(volta) else volta, status_code=303)
    except Exception as exc:  # noqa: BLE001
        aviso = erro(exc)
        if ajax:
            return _resposta_ajax(False, aviso, "error")
        toast(request, "error", aviso)
        return RedirectResponse(volta(None) if callable(volta) else volta, status_code=303)


def _ip_do_navegador(request: Request) -> str | None:
    return request.client.host if request.client else None


def _formas_da_empresa(ctx):
    """Formas de pagamento ativas da empresa do caixa (o caixa enxerga várias empresas; sem o filtro, cada forma repete por empresa)."""
    return Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", _uuid(ctx["company_id"])))


def _uuid(valor: str):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError):
        raise ValueError("Registro inválido.") from None


# ---------------------------------------------------------------- lista de caixas: busca, filtros e agrupar por
FILTROS_CAIXA = [("abertos", "situacao", "Abertos"), ("fechados", "situacao", "Fechados"),
                 ("com_computador", "computador", "Com computador"), ("sem_computador", "computador", "Sem computador")]
GRUPOS_CAIXA = [("situacao", "Situação"), ("computador", "Computador")]


def _url_lista(q: str, f: list[str], g: str) -> str:
    from urllib.parse import urlencode

    pares = [("lista", "1")] + ([("q", q)] if q else []) + [("f", x) for x in f] + ([("g", g)] if g else [])
    return "/pdv/?" + urlencode(pares)


def _busca_caixas(caixas: list[dict], q: str, f: list[str], g: str) -> dict:
    """Filtra e agrupa a lista de caixas como a lista padrão (mesmos parâmetros q, f e g)."""
    validos = {k for k, _grp, _r in FILTROS_CAIXA}
    f = [x for x in f if x in validos]
    g = g if g in dict(GRUPOS_CAIXA) else ""
    termo = (q or "").strip().lower()

    def passa(c: dict) -> bool:
        if termo and termo not in f"{c['codigo']} {c['nome']} {c['computador']}".lower():
            return False
        sit = {x for x in f if x in ("abertos", "fechados")}
        if sit and not (("abertos" in sit and c["aberta"]) or ("fechados" in sit and not c["aberta"])):
            return False
        pc = {x for x in f if x in ("com_computador", "sem_computador")}
        if pc and not (("com_computador" in pc and c["computador"]) or ("sem_computador" in pc and not c["computador"])):
            return False
        return True

    lista = [c for c in caixas if passa(c)]
    grupos = None
    if g:
        grupos = {}
        for c in lista:
            chave = ("Aberto" if c["aberta"] else "Fechado") if g == "situacao" else (c["computador"] or "Sem computador")
            grupos.setdefault(chave, []).append(c)
        grupos = sorted(grupos.items())
    rotulos = {k: r for k, _grp, r in FILTROS_CAIXA}
    facets = ([{"kind": "search", "label": q, "remove": _url_lista("", f, g)}] if termo else []) + \
        [{"kind": "filter", "label": rotulos[x], "remove": _url_lista(q, [y for y in f if y != x], g)} for x in f] + \
        ([{"kind": "group", "label": dict(GRUPOS_CAIXA)[g], "remove": _url_lista(q, f, "")}] if g else [])
    return {"caixas": lista, "groups": grupos, "facets": facets, "q": termo and q.strip(), "f": f, "g": g,
            "filter_options": FILTROS_CAIXA, "group_options": GRUPOS_CAIXA}


# ---------------------------------------------------------------- abertura de caixa (etapa 1)
@router.get("/pdv", response_class=HTMLResponse)
def pdv(request: Request, lista: str = "", q: str = "", g: str = ""):
    env_of, _erro, load_context, render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return render(request, "pdv.html", ctx, caixas=[], sem_empresa=True, q="", f=[], g="", facets=[],
                      filter_options=[], group_options=[], groups=None, caixas_total=0)
    with env_of(ctx) as env:
        terminal = _terminal.painel(request, env, ctx)
        todos = _caixas(env)
        caixas = _terminal.filtrar_caixas(terminal, todos)
    if terminal["caixa_id"] and terminal["caixa_aberto"] and not lista:
        # Computador que já opera um caixa abre a tela de venda direto; ?lista=1 mostra a lista de caixas.
        resposta = RedirectResponse(f"/pdv/caixa/{terminal['caixa_id']}", status_code=303)
        _terminal.garantir_cookie(request, resposta, terminal["token"])
        return resposta
    proximo = len(todos) + 1
    busca = _busca_caixas(caixas, q, request.query_params.getlist("f"), g)
    resposta = render(request, "pdv.html", ctx, sem_empresa=False, terminal=terminal, caixas_total=len(caixas),
                      proximo_codigo=f"CX{proximo:02d}", proximo_nome=f"Caixa {proximo:02d}", **busca)
    _terminal.garantir_cookie(request, resposta, terminal["token"])
    return resposta


@router.get("/pdv/", response_class=HTMLResponse)
def pdv_barra(request: Request, lista: str = "", q: str = "", g: str = ""):
    """Mesma lista de caixas, com barra no fim: o manifesto e o service worker usam o escopo /pdv/."""
    return pdv(request, lista, q, g)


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
            vals = {"codigo": codigo.strip() or "CX01", "nome": nome.strip() or "Caixa 1",
                    **T.capturar(_ip_do_navegador(request))}
            ponto = _ponto(env)
            if ponto and "ponto_estoque_id" in env["fin.caixa"]._fields:
                vals["ponto_estoque_id"] = ponto.id
            caixa = env["fin.caixa"].create(vals)
            _terminal.vincular_ao_criar(request, env, ctx, caixa)
            _abrir(env, caixa, valor, ctx["user"]["id"])
            nome = caixa.nome
        toast(request, "success", f"{nome} aberto com fundo de {_brl(valor)}.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
    return RedirectResponse("/pdv", status_code=303)


@router.post("/pdv/caixa/{caixa_id}/editar")
def editar_caixa(request: Request, caixa_id: str, codigo: str = Form(""), nome: str = Form(""),
                 nome_computador: str = Form(""), ip: str = Form("", alias="ip_local"), mac: str = Form(""),
                 identificador_dispositivo: str = Form("")):
    def fn(env, ctx):
        caixa = env["fin.caixa"].browse([_uuid(caixa_id)])
        if not caixa:
            raise ValueError("Este caixa não existe nesta loja.")
        if not codigo.strip() or not nome.strip():
            raise ValueError("Informe o código e o nome do caixa.")
        caixa.write({
            "codigo": codigo.strip(), "nome": nome.strip(),
            "nome_computador": nome_computador.strip() or None,
            "ip_local": T.normalizar_ip(ip), "mac": T.normalizar_mac(mac),
            "identificador_dispositivo": identificador_dispositivo.strip() or None,
        })
        return caixa
    return _acao(request, fn, "Caixa atualizado.", "/pdv")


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
            sessao = _abrir(env, caixa, valor, ctx["user"]["id"])
            nome = caixa.nome
        toast(request, "success", f"{nome} aberto. O fundo de troco é {_brl(valor)}.")
        # o comprovante de abertura sai na impressora do caixa (static/pdv_impressao.js lê o pedido na URL)
        return RedirectResponse(f"/pdv?imprimir=abertura:{sessao.id}", status_code=303)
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
                       "origem": i.origem_quantidade, "produto_id": str(i.produto_id), "foto": False})
    if linhas:  # só o último item aparece em destaque: a foto dele é a única que a tela carrega
        ultimo = linhas[-1]
        ultimo["foto"] = bool(env["core.produto"].browse([_uuid(ultimo["produto_id"])]).imagem)
    return linhas


def _dados_caixa(env, ctx, caixa_id: str) -> dict:
    """Tudo que a tela do caixa mostra. A tela inteira e o painel (cupom, destaque e totais) usam o mesmo."""
    c = env["fin.caixa"].browse([_uuid(caixa_id)])
    if not c:
        raise ValueError("Este caixa não existe nesta loja.")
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
        "formas": [{"id": str(f.id), "nome": f.nome, "tipo": f.tipo} for f in
                   env["pgto.forma"].search(_formas_da_empresa(ctx), order="nome", limit=50)],
        "suspensas": [{"id": str(s.id), "total": S.totais(env, s.id)["total_liquido"]} for s in suspensas],
        "pode_cancelar": S.pode(env, "pode_cancelar"),
        "pode_desconto": S.pode(env, "pode_autorizar_desconto"),
        "limite_desconto": S._limite_desconto(env),
        "fundo": sessao.fundo_troco,
        "sessao_id": str(sessao.id),
        "usuario_id": str(ctx["user"]["id"]),
        "operador": ctx["user"].get("nome") or ctx["user"].get("login") or "",
        "empresa": next((x["nome"] for x in ctx.get("companies", []) if str(x["id"]) == str(ctx.get("company_id"))), ""),
        "identidade": _identidade_visual(env),
        "produtos": [],
        "clientes": [],
        "empresa_id": str(ctx.get("company_id") or ""),
        "turno": sessao.aberta_em,
        "impressoras": _T.impressoras_do_caixa(env, c.id),
    }
    dados["bloqueio_pagamento"] = S.motivo_bloqueio_pagamento(env, venda, dados["totais"]) if dados["totais"] else ""
    dados["promocoes_ativas"] = P.campanhas_ativas(env)
    if dados["totais"] and not dados["bloqueio_pagamento"]:
        cotacao = P.cotar(env, venda)
        if cotacao:
            dados["totais"] = cotacao["totais"]
            for i in dados["itens"]:
                liquido = cotacao["resultado"].totais_itens[i["id"]]
                i["desconto"] = (i["subtotal"] + i["desconto"]) - liquido
                i["subtotal"] = liquido
    dados["caixa"]["numero"], dados["caixa"]["serie"] = c.numero, c.serie_nfce
    from .pdv_nfce_web import emite_sozinha

    dados["emite_nfce"] = emite_sozinha(env, c.id)
    dados["alerta_fila"] = _alerta_fila_nfce(env)
    return dados


def _alerta_fila_nfce(env):
    """Aviso da fila de NFC-e em contingência (12 h sem autorização, 24 h vencida, nota parada) para o caixa."""
    try:
        from ..addons.mooduo_fiscal_br import fila

        return fila.alerta(env)
    except Exception:  # noqa: BLE001 — sem módulo fiscal: a tela do caixa abre sem o aviso
        return None


@router.get("/pdv/caixa/{caixa_id}", response_class=HTMLResponse)
def caixa(request: Request, caixa_id: str, q: str = "", cliente: str = "", tela: str = "venda"):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    if _sem_empresa(request, ctx):
        return RedirectResponse("/pdv", status_code=303)
    try:
        with env_of(ctx) as env:
            dados = _dados_caixa(env, ctx, caixa_id)
            dados["produtos"] = _produtos_busca(env, q)
            dados["clientes"] = _clientes_busca(env, cliente)
        return render(request, "pdv_caixa.html", ctx, d=dados, q=q, cliente_q=cliente, tela=tela)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse("/pdv", status_code=303)


@router.get("/pdv/caixa/{caixa_id}/painel", response_class=HTMLResponse)
def painel(request: Request, caixa_id: str):
    """Fragmento da tela (destaque, cupom, totais, teclas): a tela do caixa troca só isto depois de cada ação."""
    import html as _html

    from fastapi.responses import Response

    from .app import templates

    env_of, erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            dados = _dados_caixa(env, ctx, caixa_id)
    except Exception as exc:  # noqa: BLE001
        return Response(f'<div id="pdv-painel" data-erro="1">{_html.escape(erro(exc))}</div>', status_code=409,
                        media_type="text/html")
    return HTMLResponse(templates.get_template("pdv_caixa_painel.html").render({"d": dados, "request": request}))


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
        return item, _avisos_estoque(env)

    return _acao(request, fn, lambda r: r[1], f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/item/{item_id}/quantidade")
async def quantidade_item(request: Request, item_id: str, caixa_id: str = Form(...), quantidade: str = Form(...)):
    def fn(env, ctx):
        item = S.alterar_quantidade(env, _uuid(item_id), _num(quantidade))
        return item, _avisos_estoque(env)

    return _acao(request, fn, lambda r: r[1], f"/pdv/caixa/{caixa_id}")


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


@router.post("/pdv/caixa/{caixa_id}/promocoes")
async def cotar_promocoes(request: Request, caixa_id: str):
    form = await request.form()
    env_of, erro, load_context, _, _ = _web()
    ctx = load_context(request)
    try:
        formas = form.getlist("forma")
        if len(formas) > 4:
            raise ValueError("Informe no máximo quatro formas.")
        cupom = (form.get("cupom") or "").strip()
        if len(cupom) > 80 or any(ord(c) < 32 for c in cupom):
            raise ValueError("Cupom inválido.")
        with env_of(ctx) as env:
            caixa = env["fin.caixa"].browse(_uuid(caixa_id))
            if not caixa or caixa.company_id != env.company_id:
                raise ValueError("Caixa inválido nesta loja.")
            venda = env["pos.venda"].search(Filter.and_(Filter.eq("caixa_id", caixa.id),
                                                       Filter.eq("estado", "rascunho")), limit=1)
            if not venda or str(venda.id) != form.get("venda_id"):
                raise ValueError("A venda mudou. Confira o cupom novamente.")
            cotacao = P.cotar(env, venda, formas=[_uuid(f) for f in formas], cupom=cupom)
            t = cotacao["totais"] if cotacao else S.totais(env, venda.id)
            return JSONResponse({"ok": True, "total": str(t["total_liquido"]),
                                 "desconto": str(t["desconto"])}, headers={"Cache-Control": "no-store"})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "aviso": erro(exc)}, status_code=422)


@router.post("/pdv/caixa/{caixa_id}/finalizar")
async def finalizar(request: Request, caixa_id: str):
    form = await request.form()

    def fn(env, ctx):
        # Lido dentro da ação: valor ou forma inválidos viram aviso na tela, não erro 500.
        # Nunca ignore silenciosamente uma quinta forma enviada pelo cliente.
        for chave in form.keys():
            prefixo, _, indice = chave.rpartition("_")
            if prefixo in {"forma", "valor", "recebido"} and indice.isdigit() and int(indice) not in range(1, 5):
                raise ValueError("Use no máximo quatro formas de pagamento.")
        pagamentos = []
        for i in range(1, 5):
            forma = (form.get(f"forma_{i}") or "").strip()
            valor = (form.get(f"valor_{i}") or "").strip()
            if not forma and not valor:
                continue
            pagamentos.append({"forma_id": _uuid(forma) if forma else None, "valor": _num(valor),
                               "valor_recebido": _num(form.get(f"recebido_{i}") or valor)})
        venda = env["pos.venda"].search(Filter.and_(Filter.eq("caixa_id", _uuid(caixa_id)),
                                                    Filter.eq("estado", "rascunho")), limit=1)
        if not venda:
            raise ValueError("Não há venda em andamento neste caixa.")
        venda_informada = (form.get("venda_id") or "").strip()
        if venda_informada and venda.id != _uuid(venda_informada):
            raise ValueError("A venda mudou. Confira o cupom anterior antes de cobrar novamente.")
        cupom = (form.get("cupom") or "").strip()
        if len(cupom) > 80 or any(ord(c) < 32 for c in cupom):
            raise ValueError("Cupom inválido.")
        return S.finalizar(env, venda.id, pagamentos, vencimento=None, cupom=cupom)

    def ok(r):
        return f"Venda {r['numero']} finalizada. Total {_brl(r['total'])}" + (
            f", troco {_brl(r['troco'])}." if r["troco"] else ".")

    return _acao(request, fn, ok, lambda r: f"/pdv/venda/{r['venda_id']}/cupom?imprimir=1&emitir=1" if r else f"/pdv/caixa/{caixa_id}")


@router.get("/pdv/venda/{venda_id}/cupom", response_class=HTMLResponse)
def cupom(request: Request, venda_id: str):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    if request.query_params.get("emitir") == "1":          # logo depois de finalizar: a NFC-e sai sozinha, uma vez
        from .pdv_nfce_web import emitir_da_venda

        try:
            ok, msg = emitir_da_venda(ctx, _uuid(venda_id), automatico=True)
        except Exception as exc:  # noqa: BLE001 — a venda já está paga: o cupom abre mesmo se a nota falhar
            ok, msg = False, f"NFC-e não emitida: {erro(exc)}"
        if ok is not None:
            toast(request, "success" if ok else "error", msg)
    try:
        with env_of(ctx) as env:
            venda = env["pos.venda"].browse([_uuid(venda_id)])
            if not venda:
                raise ValueError("Esta venda não existe nesta loja.")
            itens = _itens_da_venda(env, venda)
            pags = [{"forma": env["pgto.forma"].browse([p.forma_id]).nome, "valor": p.valor,
                       "recebido": p.valor_recebido, "troco": p.troco}
                      for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=20)]
            try:
                from ..addons.mooduo_fiscal_br import servico as fiscal

                fiscal.autorizar_contingencias(env)
            except Exception:  # noqa: BLE001 — o cupom abre mesmo se a fila de contingência não sair agora
                import logging

                logging.getLogger("mooduo.pdv").exception("fila de NFC-e em contingência não processada no cupom")
            dados = {"numero": venda.numero, "estado": venda.estado, "itens": itens, "pagamentos": pags,
                     "total": venda.total_liquido, "bruto": venda.total_bruto, "desconto": venda.desconto,
                     "cliente": venda.cliente_nome or "", "documento": venda.cliente_documento or "",
                     "paga_em": venda.paga_em, "caixa": env["fin.caixa"].browse([venda.caixa_id]).nome,
                     "caixa_id": str(venda.caixa_id), "venda_id": str(venda.id),
                     "pode_cancelar": S.pode_cancelar_venda(env, venda)}
            from .pdv_nfce_web import dados_fiscais

            dados["nfce"] = dados_fiscais(env, venda)
            from .pdv_nfce_web import contingencia_no_cupom, escolha_do_caixa

            dados["nfce_pelo_cupom"] = escolha_do_caixa(env, venda.caixa_id) == "nao"
            dados["nfce_contingencia_manual"] = dados["nfce"].get("estado") == "nenhuma" and contingencia_no_cupom(env, venda)
        return render(request, "pdv_cupom.html", ctx, v=dados)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse("/pdv", status_code=303)


@router.post("/pdv/venda/{venda_id}/cancelar")
def cancelar(request: Request, venda_id: str, caixa_id: str = Form(...), justificativa: str = Form("")):
    return _acao(request, lambda env, ctx: S.cancelar(env, _uuid(venda_id), justificativa),
                 "Venda cancelada e estornada.",
                 lambda r: f"/pdv/caixa/{caixa_id}?imprimir=cancelamento:{venda_id}" if r is not None
                 else f"/pdv/caixa/{caixa_id}")


# ---------------------------------------------------------------- caixa: sangria, suprimento, fechamento
@router.post("/pdv/caixa/{caixa_id}/sangria")
def sangria(request: Request, caixa_id: str, valor: str = Form(...), motivo: str = Form("")):
    def fn(env, ctx):
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        return S.sangria(env, sessao.id, _num(valor), motivo, ctx["user"]["id"])
    return _acao(request, fn, "Sangria registrada.",
                 lambda r: f"/pdv/caixa/{caixa_id}?imprimir=sangria:{r.id}" if r is not None else f"/pdv/caixa/{caixa_id}")


@router.post("/pdv/caixa/{caixa_id}/suprimento")
def suprimento(request: Request, caixa_id: str, valor: str = Form(...), motivo: str = Form("")):
    def fn(env, ctx):
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        return S.suprimento(env, sessao.id, _num(valor), motivo, ctx["user"]["id"])
    return _acao(request, fn, "Suprimento registrado.",
                 lambda r: f"/pdv/caixa/{caixa_id}?imprimir=suprimento:{r.id}" if r is not None
                 else f"/pdv/caixa/{caixa_id}")


@router.get("/pdv/caixa/{caixa_id}/fechamento", response_class=HTMLResponse)
def fechamento(request: Request, caixa_id: str):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
            linhas = S.previa_fechamento(env, sessao.id)
            formas = [{"id": str(f.id), "nome": f.nome} for f in
                      env["pgto.forma"].search(_formas_da_empresa(ctx), order="nome", limit=50)]
            caixa_nome = env["fin.caixa"].browse([_uuid(caixa_id)]).nome
        ja = [str(l["forma_id"]) for l in linhas]
        return render(request, "pdv_fechamento.html", ctx, linhas=linhas, formas=formas, ja=ja, caixa_id=caixa_id,
                      caixa_nome=caixa_nome, sessao_id=str(sessao.id))
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(f"/pdv/caixa/{caixa_id}", status_code=303)


@router.post("/pdv/caixa/{caixa_id}/fechar")
async def fechar(request: Request, caixa_id: str):
    form = await request.form()
    fechada = {}

    def fn(env, ctx):
        contagens = {}                       # lido dentro da ação: contagem inválida vira aviso, não erro 500
        for k, v in form.multi_items():
            if k.startswith("contado_"):
                contagens[_uuid(k[len("contado_"):])] = _num(v)
        sessao = S.sessao_aberta_do_caixa(env, _uuid(caixa_id))
        fechada["id"] = sessao.id
        return S.fechar_sessao(env, sessao.id, contagens, ctx["user"]["id"])

    def ok(linhas):
        diferenca = sum((l["diferenca"] for l in linhas), Decimal("0"))
        return f"Caixa fechado. Diferença total {_brl(diferenca)}."

    # Recusado (contagem inválida, caixa já fechado...): volta à conferência para corrigir, não à lista de caixas.
    return _acao(request, fn, ok, lambda r: f"/pdv?imprimir=fechamento:{fechada['id']}" if r is not None
                 else f"/pdv/caixa/{caixa_id}/fechamento")


# ---------------------------------------------------------------- offline: service worker e envio das vendas
_SERVICE_WORKER = """
const VERSAO = 'mooduo-pdv-v3';
const CASCA = ['/static/mooduo.css', '/static/apple.css', '/static/tokens.css', '/static/mooduo.js',
  '/static/pdv_caixa.css', '/static/pdv_offline.js', '/static/pdv_pwa.js',
  '/static/mooduo-icon-192.png', '/static/mooduo-icon-512.png', '/pdv/offline'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSAO).then((c) => Promise.all(CASCA.map((u) => c.add(u).catch(() => null)))).then(() => self.skipWaiting()));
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
    // Rede primeiro: os arquivos não têm versão no nome, então cache primeiro deixaria o caixa com o JS/CSS
    // antigo depois de cada atualização. O cache só atende quando a rede falha (caixa offline).
    e.respondWith(fetch(req).then((resp) => {
      if (resp.ok) { const copia = resp.clone(); caches.open(VERSAO).then((c) => c.put(req, copia)); }
      return resp;
    }).catch(() => caches.match(req)));
    return;
  }
  if (url.pathname.startsWith('/pdv/caixa/')) {
    e.respondWith(fetch(req).then((resp) => {
      const copia = resp.clone();
      caches.open(VERSAO).then((c) => c.put(req, copia));
      return resp;
    }).catch(() => caches.match(req).then((r) => r || caches.match('/pdv/offline'))));
    return;
  }
  // Só o necessário para o app instalado: a tela do caixa já tem cache; as demais navegações
  // caem na página offline simples, sem cache agressivo de vendas ou APIs.
  if (req.mode === 'navigate' && (url.pathname === '/pdv' || url.pathname.startsWith('/pdv/'))) {
    e.respondWith(fetch(req).catch(() => caches.match('/pdv/offline')));
  }
});
"""


@router.api_route("/pdv/sw.js", methods=["GET", "HEAD"])  # HEAD: navegador/proxy checa o SW
def service_worker():
    from fastapi.responses import Response

    return Response(_SERVICE_WORKER, media_type="application/javascript",
                    headers={"Service-Worker-Allowed": "/pdv/", "Cache-Control": "no-cache"})


_MANIFESTO = {
    "name": "Mooduo PDV",
    "short_name": "Mooduo PDV",
    "description": "Caixa e vendas do Mooduo",
    "start_url": "/pdv/",
    "scope": "/pdv/",
    "display": "standalone",
    "orientation": "any",
    "background_color": "#F5F5F7",
    "theme_color": "#0B6B57",
    "icons": [
        {"src": "/static/mooduo-icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/static/mooduo-icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/static/mooduo-icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        {"src": "/static/mooduo-icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
    ],
}


@router.api_route("/pdv/manifest.webmanifest", methods=["GET", "HEAD"])
def manifesto_pdv():
    import json
    from fastapi.responses import Response

    return Response(json.dumps(_MANIFESTO), media_type="application/manifest+json",
                    headers={"Cache-Control": "public, max-age=3600"})


_OFFLINE = """<!doctype html>
<html lang="pt-BR">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0B6B57">
<title>Mooduo PDV · Sem conexão</title>
<style>
  body { font-family: system-ui, sans-serif; background: #F5F5F7; color: #1D1D1F;
         margin: 0; min-height: 100vh; display: grid; place-items: center; }
  main { max-width: 28rem; padding: 2rem; text-align: center; }
  h1 { color: #0B6B57; font-size: 1.4rem; }
  a { color: #0B6B57; }
</style>
<main>
  <h1>Mooduo PDV</h1>
  <p>Sem conexão com o servidor. Se você já tinha um caixa aberto, volte a ele ou aguarde a rede.</p>
  <p><a href="/pdv/">Tentar de novo</a></p>
</main>
</html>
"""


@router.api_route("/pdv/offline", methods=["GET", "HEAD"])
def pdv_offline():
    return HTMLResponse(_OFFLINE, headers={"Cache-Control": "no-cache"})


@router.post("/pdv/api/sincronizar")
async def sincronizar(request: Request):
    """Recebe as vendas feitas sem conexão. Cada venda é gravada na própria transação; uma recusada não para as outras."""
    from fastapi.responses import JSONResponse

    env_of, erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return JSONResponse({"erro": "Escolha a loja no topo."}, status_code=422)
    try:
        corpo = await request.json()
    except ValueError:                       # corpo que não é JSON
        corpo = None
    vendas = corpo.get("vendas") if isinstance(corpo, dict) else None
    if vendas is None:
        vendas = [] if isinstance(corpo, dict) else None
    if not isinstance(vendas, list):
        return JSONResponse({"erro": "Envio inválido: esperado {\"vendas\": [...]}."}, status_code=422)
    resultados = []
    for venda in vendas[:200]:
        if not isinstance(venda, dict):
            resultados.append({"uuid": None, "ok": False, "tentar_depois": False,
                               "erro": "Venda offline sem identificação válida."})
            continue
        venda["usuario_id"] = str(ctx["user"]["id"])
        if isinstance(corpo, dict) and corpo.get("relogio_caixa") and not venda.get("relogio_caixa"):
            venda["relogio_caixa"] = corpo.get("relogio_caixa")
        try:
            with env_of(ctx) as env:
                r = S.sincronizar_venda(env, venda)
            res = {"uuid": r["uuid"], "ok": True, "numero": r["numero"], "duplicada": r["duplicada"]}
            if r.get("recuperada"):
                res["recuperada"] = True
            if r.get("venda_id") and not r.get("duplicada"):
                res["nfce"] = _nfce_da_venda_offline(ctx, r, venda)
            resultados.append(res)
        except Exception as exc:  # noqa: BLE001
            if _transitorio(exc):           # disputa passageira no banco: o navegador tenta de novo, sem poluir os logs
                resultados.append({"uuid": venda.get("uuid"), "ok": False, "tentar_depois": True,
                                   "erro": "Servidor ocupado. A venda será enviada na próxima tentativa."})
                continue
            resultados.append({"uuid": venda.get("uuid"), "ok": False, "erro": erro(exc), "tentar_depois": False})
    return {"resultados": resultados}


def _nfce_da_venda_offline(ctx, r: dict, venda: dict) -> dict:
    """NFC-e da venda que o caixa fez sem conexão e que só chegou agora (venda recuperada, sem NFC-e gerada no
    momento da venda). Orientação do Fiscal Mooduo: nunca dhEmi retroativo (rejeição 704). Sai NFC-e normal com a
    data e hora atuais e a data original da venda vai no ``infCpl``. Se a SEFAZ não responder, a venda fica
    **pendente de documento fiscal** (``pendencia_fiscal``): o servidor NUNCA gera tpEmis 9 para venda recuperada
    (Fiscal, revisão do PR #205, B1). A NFC-e normal sai quando a SEFAZ voltar. A venda já está gravada: falha aqui não desfaz a venda, mas aparece no
    envio, no cupom (pendência fiscal) e no log."""
    import logging

    from .pdv_nfce_web import anotar_pendencia, emitir_da_venda

    del venda
    try:
        ok, msg = emitir_da_venda(ctx, r["venda_id"], automatico=True, venda_offline_em=r.get("vendida_em_caixa"),
                                  relogio_divergente=r.get("aviso_relogio"))
    except Exception as exc:  # noqa: BLE001 — a venda já está gravada; a falha fica visível, não some
        logging.getLogger("mooduo.pdv").exception("NFC-e da venda offline %s não emitida", r.get("venda_id"))
        ok, msg = False, f"NFC-e não emitida: {exc}"[:500]
        anotar_pendencia(ctx, r["venda_id"], msg)
    if ok is None:
        return {"ok": None, "mensagem": msg or ""}
    if ok and r.get("aviso_relogio"):
        msg = f"{msg} {r['aviso_relogio']} Confira a hora da venda na conciliação."
    return {"ok": bool(ok), "mensagem": msg}


def _transitorio(exc: BaseException) -> bool:
    """Falhas que passam sozinhas (trava, conflito de serialização, deadlock): não são erro da venda."""
    from psycopg import errors as pgerr

    return isinstance(exc, (pgerr.LockNotAvailable, pgerr.SerializationFailure, pgerr.DeadlockDetected))
