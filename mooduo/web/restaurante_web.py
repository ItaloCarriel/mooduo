"""Restaurante: lançar itens na comanda, enviar à cozinha e a tela da cozinha (KDS) com WebSocket."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .. import db
from ..addons.mooduo_pos_restaurant import conta as CT
from ..addons.mooduo_pos_restaurant import faturamento as FT
from ..addons.mooduo_pos_restaurant import dmuch as DM
from ..addons.mooduo_pos_restaurant import ifood as IF
from ..addons.mooduo_pos_restaurant import midia as MD
from ..addons.mooduo_pos_restaurant import painel as PN
from ..addons.mooduo_pos_restaurant import terminal as TM
from ..addons.mooduo_pos_restaurant import salao as SL
from ..addons.mooduo_pos_restaurant import servico as RS
from ..addons.mooduo_pos_restaurant.servico import RestauranteErro
from ..orm import Filter
from . import painel_lista_origem
from . import restaurante_nav as NAV
from .records import CONFIG

router = APIRouter()
ESTACOES = [("todas", "Todas"), ("cozinha", "Cozinha"), ("bar", "Bar"), ("sobremesa", "Sobremesa")]


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


# ------------------------------------------------------------------ botões da comanda
def botoes_mesa(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"/restaurante/qr-das-mesas?mesa={rec.id}", "label": "QR da mesa", "method": "get", "primary": True},
            {"url": f"/restaurante/mesas/{rec.id}/novo-codigo", "label": "Gerar novo QR",
             "confirm": "O QR impresso até agora deixa de funcionar. Imprima o novo.", "confirm_title": "Gerar novo QR?"}]


def botoes(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/restaurante/{rec.id}"
    if rec.estado == "fechada":
        out = [{"url": base + "/conferencia", "label": "Imprimir conferência", "method": "get"},
               {"url": base + "/conta", "label": "Conta e pagamento", "method": "get"}]
        if not rec.movimento_id:
            out.insert(0, {"url": base + "/faturar", "label": "Gerar fatura", "primary": True,
                           "confirm": "Cria o pedido e a fatura do consumidor final (sem a taxa de serviço).",
                           "confirm_title": "Gerar a fatura?"})
        else:
            out.insert(0, {"url": base + "/nfce", "label": "Emitir NFC-e", "primary": True,
                           "emitindo": "Emitindo a NFC-e desta comanda…",
                           "confirm": "Emite a NFC-e desta comanda. A empresa precisa estar habilitada na aba Fiscal, com "
                                      "certificado válido. Em Produção a nota vale de verdade.",
                           "confirm_title": "Emitir a NFC-e?"})
            out.append({"url": f"/financeiro/movimentos/{rec.movimento_id}", "label": "Abrir fatura", "method": "get"})
        return out
    if rec.estado != "aberta":
        return []
    return [
        {"url": base + "/lancar", "label": "Lançar itens", "method": "get", "primary": True},
        {"url": base + "/enviar", "label": "Enviar à cozinha"},
        {"url": base + "/conferencia?auto=1", "label": "Imprimir conferência", "method": "get"},
        {"url": base + "/conta", "label": "Conta e pagamento", "method": "get"},
        {"url": base + "/fechar", "label": "Fechar", "emitindo": "Fechando a comanda e emitindo a NFC-e…",
         "confirm": "Só fecha se todos os itens já foram entregues.", "confirm_title": "Fechar a comanda?"},
        {"url": base + "/cancelar", "label": "Cancelar",
         "confirm": "A comanda e os itens ainda não preparados são cancelados e a mesa fica livre.",
         "confirm_title": "Cancelar esta comanda?"},
    ]


CONFIG["rest.comanda"]["flow_buttons"] = botoes
CONFIG["rest.mesa"]["flow_buttons"] = botoes_mesa


def _acao(request: Request, rid, fn, ok: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            fn(env)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(f"/restaurante/{rid}", status_code=303)
    toast(request, "success", ok)
    return RedirectResponse(f"/restaurante/{rid}", status_code=303)


@router.post("/restaurante/{rid}/enviar")
def comanda_enviar(request: Request, rid: uuid.UUID):
    def f(env):
        n = RS.enviar_a_cozinha(env, rid)
        request.session["_n_enviados"] = n

    return _acao(request, rid, f, "Itens enviados à cozinha.")


@router.post("/restaurante/{rid}/fechar")
def comanda_fechar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, lambda env: RS.fechar_comanda(env, rid), "Comanda fechada.")


@router.post("/restaurante/{rid}/faturar")
def comanda_faturar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, lambda env: FT.faturar_comanda(env, rid), "Fatura gerada.")


@router.post("/restaurante/{rid}/nfce")
def comanda_nfce(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            situacao = FT.emitir_nfce(env, rid, levantar=False)        # o erro fiscal fica anotado na comanda
            erro = None if situacao is not None else env["rest.comanda"].browse([rid]).fiscal_obs
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(f"/restaurante/{rid}", status_code=303)
    if erro:
        toast(request, "error", erro)
    else:
        toast(request, "success", f"NFC-e: {situacao}.")
    return RedirectResponse(f"/restaurante/{rid}", status_code=303)


@router.post("/restaurante/{rid}/cancelar")
def comanda_cancelar(request: Request, rid: uuid.UUID, motivo: str = Form("Cancelada pelo operador")):
    return _acao(request, rid, lambda env: RS.cancelar_comanda(env, rid, motivo=motivo), "Comanda cancelada.")


@router.post("/restaurante/itens-comanda/{lid}/cancelar")
def item_cancelar(request: Request, lid: uuid.UUID, motivo: str = Form("")):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    volta = "/restaurante"
    try:
        with env_of(ctx) as env:
            linha = env["rest.comanda_item"].browse([lid])
            volta = f"/restaurante/{linha.comanda_id}" if linha else volta
            RS.cancelar_item(env, lid, motivo=motivo, gerente=bool(ctx["user"].get("is_admin")))
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Item cancelado.")
    return RedirectResponse(volta, status_code=303)


# ------------------------------------------------------------------ lançar itens
@router.get("/restaurante/{rid}/lancar", response_class=HTMLResponse)
def lancar_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        comanda = env["rest.comanda"].browse([rid])
        if not comanda or comanda.estado != "aberta":
            toast(request, "error", "Comanda não encontrada ou já fechada.")
            return RedirectResponse("/restaurante", status_code=303)
        por_cat = SL.cardapio_disponivel(env)
        lancados = [{"id": i.id, "descricao": i.descricao, "quantidade": i.quantidade, "subtotal": i.subtotal,
                     "estado": i.estado, "mods": [m["nome"] for m in (i.modificadores or [])], "origem": i.origem}
                    for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), order="sequencia, id", limit=500)]
        info = {"id": comanda.id, "nome": comanda.nome, "total": comanda.total, "mesa_id": comanda.mesa_id}
    return render(request, "restaurante_lancar.html", ctx, comanda=info, categorias=por_cat, lancados=lancados)


@router.post("/restaurante/{rid}/lancar")
async def lancar(request: Request, rid: uuid.UUID):
    form = await request.form()
    try:
        iid = uuid.UUID(str(form.get("item_id")))
        mods = [uuid.UUID(v) for v in form.getlist("mod")]
    except (ValueError, TypeError):
        iid, mods = None, []
    return _lancar_resposta(request, rid, iid, form.get("quantidade") or "1", mods, str(form.get("observacao") or ""))


def _erro(msg):
    raise RestauranteErro(msg)


def _lancar_resposta(request, rid, iid, qtd, mods, obs):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            if not iid:
                _erro("Escolha um item.")
            RS.adicionar_item(env, rid, iid, quantidade=qtd, modificadores=mods, observacao=obs)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(f"/restaurante/{rid}/lancar", status_code=303)
    toast(request, "success", "Item lançado.")
    return RedirectResponse(f"/restaurante/{rid}/lancar", status_code=303)


# ------------------------------------------------------------------ conta e pagamento
@router.get("/restaurante/{rid}/conta", response_class=HTMLResponse)
def conta_pagina(request: Request, rid: uuid.UUID, dividir: int = 0):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        comanda = env["rest.comanda"].browse([rid])
        if not comanda:
            toast(request, "error", "Comanda não encontrada nesta empresa.")
            return RedirectResponse("/restaurante", status_code=303)
        c = CT.conta(env, rid)
        partes, aviso = [], None
        if dividir and comanda.estado == "aberta":
            try:
                partes = CT.dividir_igual(env, rid, dividir)
            except RestauranteErro as exc:
                aviso = str(exc)
        pags = [{"id": p.id, "forma": p.forma, "valor": p.valor, "pessoa": p.pessoa or "", "estado": p.estado,
                 "copia_cola": p.pix_copia_cola if p.estado == "pendente" else ""}
                for p in CT._pagamentos(env, rid)]
        info = {"id": comanda.id, "nome": comanda.nome, "estado": comanda.estado, "tipo": comanda.tipo}
        pix_ligado = _pix_ligado(env)
    return render(request, "restaurante_conta.html", ctx, comanda=info, c=c, pagamentos=pags, partes=partes, aviso=aviso,
                  dividir=dividir, pix_ligado=pix_ligado)


def _pix_ligado(env) -> bool:
    from ..addons.mooduo_settings.models import get_value

    return (get_value(env, "restaurante.pix_gateway") or "nenhum") != "nenhum"


def _volta_conta(request, rid, fn, ok):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            fn(env)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(f"/restaurante/{rid}/conta", status_code=303)
    toast(request, "success", ok)
    return RedirectResponse(f"/restaurante/{rid}/conta", status_code=303)


@router.get("/restaurante/{rid}/conferencia", response_class=HTMLResponse)
def conferencia(request: Request, rid: uuid.UUID, formato: str = "termica", auto: int = 0):
    """Folha para o cliente conferir o pedido antes de pagar e fechar (bobina de 80 mm ou A4)."""
    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    from .app import templates

    with env_of(ctx) as env:
        try:
            d = CT.dados_da_conferencia(env, rid)
        except RestauranteErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/restaurante", status_code=303)
    return templates.TemplateResponse(request, "restaurante_conferencia.html",
                                      {"request": request, "d": d, "formato": "a4" if formato == "a4" else "termica",
                                       "auto": bool(auto)})


@router.post("/restaurante/{rid}/conta/taxa")
def conta_taxa(request: Request, rid: uuid.UUID, taxa: str = Form("0")):
    return _volta_conta(request, rid, lambda env: CT.definir_taxa(env, rid, taxa.replace(",", ".") or "0"),
                        "Taxa de serviço atualizada.")


@router.post("/restaurante/{rid}/conta/pagar")
def conta_pagar(request: Request, rid: uuid.UUID, forma: str = Form("dinheiro"), valor: str = Form("0"),
                pessoa: str = Form(""), chave: str = Form("")):
    return _volta_conta(request, rid, lambda env: CT.registrar_pagamento(
        env, rid, forma, valor.replace(",", ".") or "0", pessoa=pessoa.strip(), client_request_id=chave.strip() or None),
        "Pagamento registrado.")


@router.post("/restaurante/{rid}/conta/pix/{pid}/verificar")
def conta_pix_verificar(request: Request, rid: uuid.UUID, pid: uuid.UUID):
    def f(env):
        if not CT.confirmar_pix(env, pid):
            raise RestauranteErro("O Pix ainda não foi pago.")

    return _volta_conta(request, rid, f, "Pix confirmado.")


@router.post("/restaurante/{rid}/conta/pagamento/{pid}/cancelar")
def conta_pagamento_cancelar(request: Request, rid: uuid.UUID, pid: uuid.UUID):
    return _volta_conta(request, rid, lambda env: CT.cancelar_pagamento(env, pid), "Pagamento cancelado.")


@router.post("/api/restaurante/pix/aviso/{empresa}/{segredo}")
async def pix_aviso(request: Request, empresa: uuid.UUID, segredo: str):
    """Aviso do gateway: o corpo só diz qual cobrança mudou; quem confirma é a consulta ao gateway."""
    import hmac

    from ..addons.mooduo_settings.models import get_value

    try:
        corpo = await request.json()
    except Exception:  # noqa: BLE001
        corpo = {}
    pix_id = str(((corpo or {}).get("data") or {}).get("id") or request.query_params.get("data.id") or "")
    with db.pooled_env(user_id=None, company_id=empresa, company_ids=[empresa]) as env:
        esperado = str(get_value(env, "restaurante.pix_webhook") or "")
        if not esperado or not hmac.compare_digest(esperado, segredo):
            return JSONResponse({"ok": False}, status_code=403)
        if pix_id:
            try:
                CT.confirmar_pix_por_codigo(env, pix_id)
            except CT.PagamentoEmRevisao:
                # O aviso não foi processado. Não confirme a baixa nem peça
                # nova cobrança; o registro pendente deve ser conciliado.
                return JSONResponse({"ok": False, "erro": "Recebimento em revisão."}, status_code=503)
            except RestauranteErro:
                pass                                   # cobrança de outra empresa, cancelada ou gateway fora: o aviso é reenviado
    return {"ok": True}


# ------------------------------------------------------------------ KDS
@router.get("/restaurante/kds", response_class=HTMLResponse)
def kds_pagina(request: Request, estacao: str = "todas"):
    _env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    estacao = estacao if estacao in dict(ESTACOES) else "todas"
    return render(request, "restaurante_kds.html", ctx, estacao=estacao, estacoes=ESTACOES)


@router.get("/restaurante/kds/dados")
def kds_dados(request: Request, estacao: str = "todas"):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        return {"itens": RS.fila_kds(env, estacao)}


@router.post("/restaurante/kds/item/{lid}/{acao}")
def kds_mover(request: Request, lid: uuid.UUID, acao: str):
    env_of, friendly_error, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            RS.mover_item(env, lid, acao)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "erro": str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc)},
                            status_code=400)
    return {"ok": True}


def _empresas_do_socket(ws: WebSocket) -> set[str] | None:
    """Empresas da sessão do usuário; None se não estiver logado."""
    uid = ws.session.get("uid")
    if not uid:
        return None
    with db.init_pool().connection() as conn:
        rows = conn.execute(
            """SELECT uc.company_id FROM core_user_company uc JOIN core_user u ON u.id = uc.user_id
                WHERE u.id = %s AND u.ativo""", (uid,)).fetchall()
    return {str(r[0]) for r in rows} or None


def _esperar_aviso(conn, empresas: set[str], tempo: float = 2.0) -> bool:
    """Bloqueia até ``tempo`` s; True se chegou aviso de uma empresa do usuário."""
    for n in conn.notifies(timeout=tempo, stop_after=1):
        if n.payload in empresas:
            return True
    return False


@router.websocket("/restaurante/kds/ws")
async def kds_ws(ws: WebSocket):
    empresas = _empresas_do_socket(ws)
    if not empresas:
        await ws.close(code=4401)
        return
    await ws.accept()
    conn = db.connect()                                   # conexão própria: LISTEN fica fora do pool
    try:
        conn.execute(f"LISTEN {RS.CANAL_KDS}")
        await ws.send_text("pronto")
        while True:
            avisou = await asyncio.to_thread(_esperar_aviso, conn, empresas)
            await ws.send_text("mudou" if avisou else "ping")      # o "ping" também revela a tela que foi fechada
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        conn.close()


# ------------------------------------------------------------------ mapa do salão e QR das mesas
@router.get("/restaurante/mapa", response_class=HTMLResponse)
def mapa_pagina(request: Request):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        areas = SL.mapa_por_area(env)
        lista_areas = [(a["id"], a["nome"]) for a in areas if a["id"]]
        fila = {f["id"]: f for f in PN.fila_caixa(env)}
        soltas = [dict(f, cliente=(env["rest.comanda"].browse([f["id"]]).cliente_nome or ""))
                  for f in fila.values() if f["tipo"] != "salao"]
        dividir_ligado = _dividir_ligado(env)
        meus = NAV.papeis_do_usuario(env)
        clientes = {m["comanda_id"]: (env["rest.comanda"].browse([m["comanda_id"]]).cliente_nome or "")
                    for a in areas for m in a["mesas"] if m["comanda_id"]}
    mesas = [m for a in areas for m in a["mesas"]]
    for m in mesas:
        m["cliente"] = clientes.get(m["comanda_id"], "")
        f = fila.get(m["comanda_id"]) if m["comanda_id"] else None
        m["itens"], m["minutos"] = (f["itens"], f["minutos"]) if f else (0, 0)
        if f:                                   # o cartão mostra o mesmo total do painel e do caixa (com a taxa)
            m["total"], m["pago"], m["restante"], m["pendentes"] = f["total"], f["pago"], f["restante"], f["pendentes"]
        m["chamado_antigo"] = bool(m["chamado"]) and (not m["comanda_id"] or m["chamado_min"] >= _CHAMADO_ANTIGO_MIN)
        m["estado"] = ("conta" if m["chamado"] == "conta" and not m["chamado_antigo"] else "ocupada") if m["comanda_id"] else "livre"
    contagem = {"todas": len(mesas) + len(soltas), "livre": sum(1 for m in mesas if m["estado"] == "livre"),
                "ocupada": sum(1 for m in mesas if m["estado"] == "ocupada"), "conta": sum(1 for m in mesas if m["estado"] == "conta"),
                "chamado": sum(1 for m in mesas if m["chamado"]), "soltas": len(soltas)}
    em_aberto = sum((f["restante"] for f in fila.values()), Decimal("0"))
    return render(request, "restaurante_mapa.html", ctx, mesas=mesas, areas=areas, lista_areas=lista_areas, soltas=soltas,
                  dividir_ligado=dividir_ligado, contagem=contagem, em_aberto=em_aberto,
                  trilho=NAV.grupos_visiveis(meus, so_trilho=True), pode_cadastros=NAV.pode_cadastros(meus))


# Chamado da mesa com mais de 2 h (ou numa mesa já livre) é sobra de um atendimento: aparece discreto, sem piscar.
_CHAMADO_ANTIGO_MIN = 120


def _dividir_ligado(env) -> bool:
    from ..addons.mooduo_settings.models import get_value

    return get_value(env, "restaurante.dividir_conta") is not False


# ------------------------------------------------------------------ salão em PDV: painel lateral e modal de fechamento
# Só cola as telas: as regras são as da conta (CT), da comanda (RS), do salão (SL) e do caixa (PN).
_SITUACAO_ITEM = {"novo": "Novo", "enviado": "Na cozinha", "preparando": "Preparando", "pronto": "Pronto",
                  "entregue": "Entregue", "cancelado": "Cancelado"}
_TIPO_COMANDA = {"salao": "Salão", "retirada": "Balcão", "delivery": "Delivery"}


def _num(txt) -> Decimal:
    """Valor digitado na tela: "1.234,56", "164,00", "164.00" ou "R$ 12"."""
    s = str(txt or "").replace("R$", "").replace(" ", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or "0")
    except Exception:  # noqa: BLE001
        raise RestauranteErro("Valor inválido.") from None


def _fragmento(request: Request, ctx: dict, nome: str, **kw):
    """Pedaço de tela (painel ou modal) devolvido ao fetch, no fuso da empresa."""
    from .app import _tz, company_setting, templates

    _tz.set(company_setting(ctx, "geral.fuso") or "America/Manaus")
    return templates.TemplateResponse(request, nome, {"request": request, "ctx": ctx, **kw})


def _hora(v) -> str:
    from .app import fmt_dt

    return (fmt_dt(v) or "")[-5:] if v else ""


def _minutos(desde) -> int:
    return max(int((clock_now() - desde).total_seconds() // 60), 0) if desde else 0


def _dados_painel(env, mesa_id=None, comanda_id=None) -> dict:
    mesa = env["rest.mesa"].browse([mesa_id]) if mesa_id else None
    c = None
    if comanda_id:
        c = env["rest.comanda"].browse([comanda_id])
        if c and c.mesa_id and not mesa:
            mesa = env["rest.mesa"].browse([c.mesa_id])
    elif mesa:
        c = SL.comanda_aberta_da_mesa(env, mesa.id)
    if (mesa_id and not mesa) or (comanda_id and not c):
        raise RestauranteErro("Mesa ou comanda não encontrada nesta empresa.")
    filtro = [Filter.eq("estado", "fechada"), Filter.ge("fechada_em", PN.inicio_do_periodo(1))]
    if mesa:
        filtro.append(Filter.eq("mesa_id", mesa.id))
    fechadas = [{"id": f.id, "nome": f.nome, "hora": _hora(f.fechada_em), "total": CT.conta(env, f.id)["total"],
                 "cliente": f.cliente_nome or "", "fatura": bool(f.movimento_id), "fiscal_obs": f.fiscal_obs or ""}
                for f in env["rest.comanda"].search(Filter.and_(*filtro), order="fechada_em desc", limit=30)]
    d = {"mesa": {"id": mesa.id, "nome": mesa.nome, "lugares": mesa.lugares, "chamado": mesa.chamado_motivo if mesa.chamado_em else None}
             if mesa else None,
         "comanda": None, "itens": [], "fechadas": fechadas}
    if not c:
        return d
    itens = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id), order="sequencia, id", limit=500)]
    vivos = [i for i in itens if i.estado != "cancelado"]
    d["comanda"] = {"id": c.id, "nome": c.nome, "estado": c.estado, "tipo": _TIPO_COMANDA.get(c.tipo, c.tipo),
                    "cliente": c.cliente_nome or "", "hora": _hora(c.aberta_em), "minutos": _minutos(c.aberta_em),
                    "fiscal_obs": c.fiscal_obs or "", "fatura": bool(c.movimento_id)}
    d["itens"] = [{"id": i.id, "descricao": i.descricao, "quantidade": f"{i.quantidade.normalize():f}", "subtotal": i.subtotal,
                   "estado": i.estado, "situacao": _SITUACAO_ITEM.get(i.estado, i.estado),
                   "mods": [m.get("nome", "") for m in (i.modificadores or [])], "observacao": i.observacao or ""}
                  for i in itens]
    d["conta"] = CT.conta(env, c.id)
    d["n_itens"] = len(vivos)
    d["novos"] = sum(1 for i in vivos if i.estado == "novo")
    d["pendentes"] = sum(1 for i in vivos if i.estado != "entregue")
    d["dividir_ligado"] = _dividir_ligado(env)
    d["prontos"] = sum(1 for i in vivos if i.estado == "pronto")
    d["na_cozinha"] = sum(1 for i in vivos if i.estado in ("enviado", "preparando"))
    d["entregues"] = sum(1 for i in vivos if i.estado == "entregue")
    return d


def _dados_fechar(env, rid, dividir: int = 0, forma_escolhida: str = "") -> dict:
    comanda = env["rest.comanda"].browse([rid])
    if not comanda:
        raise RestauranteErro("Comanda não encontrada nesta empresa.")
    c = CT.conta(env, rid)
    vivos = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), limit=2000) if i.estado != "cancelado"]
    pendentes = sum(1 for i in vivos if i.estado != "entregue")
    partes, aviso = [], None
    if dividir and comanda.estado == "aberta":
        try:
            partes = CT.dividir_igual(env, rid, dividir)
        except RestauranteErro as exc:
            aviso = str(exc)
    pags = [{"id": p.id, "forma": CT._ROTULO_FORMA.get(p.forma, p.forma), "valor": p.valor, "pessoa": p.pessoa or "",
             "estado": p.estado, "copia_cola": p.pix_copia_cola if p.estado == "pendente" else ""}
            for p in CT._pagamentos(env, rid)]
    mesa = env["rest.mesa"].browse([comanda.mesa_id]) if comanda.mesa_id else None
    pix_ligado = _pix_ligado(env)
    itens = [{"descricao": i.descricao, "quantidade": f"{i.quantidade.normalize():f}", "subtotal": i.subtotal,
              "entregue": i.estado == "entregue"} for i in vivos]
    return {"id": comanda.id, "itens": itens, "formas": _formas_salao(env, pix_ligado), "nome": comanda.nome, "estado": comanda.estado, "mesa": mesa.nome if mesa else "",
            "mesa_id": comanda.mesa_id, "tipo": _TIPO_COMANDA.get(comanda.tipo, comanda.tipo), "c": c, "pagamentos": pags,
            "n_itens": len(vivos), "pendentes": pendentes, "partes": partes, "aviso": aviso, "dividir": dividir,
            "dividir_ligado": _dividir_ligado(env), "pix_ligado": pix_ligado, "forma_escolhida": forma_escolhida,
            "fiscal_obs": comanda.fiscal_obs or "", "fatura": bool(comanda.movimento_id),
            "pode_fechar": comanda.estado == "aberta" and bool(vivos) and pendentes == 0 and c["a_pagar"] <= 0 and c["pendente"] <= 0}


_FORMAS_PADRAO = [("dinheiro", "Dinheiro"), ("cartao_credito", "Crédito"), ("cartao_debito", "Débito"), ("pix", "Pix")]
_ORDEM_FORMA = {k: i for i, (k, _n) in enumerate(_FORMAS_PADRAO)}


def _formas_salao(env, pix_ligado: bool) -> list[dict]:
    """Formas de Configurações › Operação que a conta do restaurante sabe receber (dinheiro, cartão e Pix).

    O pagamento continua gravado pelo tipo (registrar_pagamento); o cadastro decide quais aparecem e com que nome.
    Sem nenhuma cadastrada, ficam as 4 de sempre."""
    vistas = []
    if "pgto.forma" in env:
        for f in env["pgto.forma"].search(Filter.eq("ativo", True), order="nome", limit=50):
            if f.tipo in _ORDEM_FORMA and (f.tipo != "pix" or pix_ligado):
                vistas.append({"codigo": f.tipo, "nome": f.nome})
    if not vistas:
        vistas = [{"codigo": k, "nome": n} for k, n in _FORMAS_PADRAO if k != "pix" or pix_ligado]
    vistas.sort(key=lambda f: (_ORDEM_FORMA[f["codigo"]], f["nome"]))
    return vistas


def _erro_txt(exc, friendly_error) -> str:
    return str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc)


@router.get("/restaurante/mapa/painel", response_class=HTMLResponse)
def salao_painel(request: Request, mesa: uuid.UUID | None = None, comanda: uuid.UUID | None = None):
    """Painel lateral do salão: produtos da comanda, cliente, hora, total e as fechadas de hoje."""
    env_of, friendly_error, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            d = _dados_painel(env, mesa, comanda)
    except Exception as exc:  # noqa: BLE001
        return _fragmento(request, ctx, "restaurante_salao_painel.html", d=None, erro=_erro_txt(exc, friendly_error))
    return _fragmento(request, ctx, "restaurante_salao_painel.html", d=d)


def _painel_apos(request, fn, ok: str):
    """Ação rápida do painel (enviar à cozinha, marcar entregue): devolve o painel atualizado com a mensagem."""
    env_of, friendly_error, load_context, _render, _toast = _web()
    ctx = load_context(request)
    erro = None
    try:
        with env_of(ctx) as env:
            comanda_id = fn(env)
    except Exception as exc:  # noqa: BLE001
        erro, comanda_id = _erro_txt(exc, friendly_error), None
    if comanda_id is None:
        return _fragmento(request, ctx, "restaurante_salao_painel.html", d=None, erro=erro)
    with env_of(ctx) as env:
        d = _dados_painel(env, None, comanda_id)
    return _fragmento(request, ctx, "restaurante_salao_painel.html", d=d, ok=ok)


@router.post("/restaurante/mapa/comanda/{rid}/enviar", response_class=HTMLResponse)
def salao_enviar(request: Request, rid: uuid.UUID):
    def f(env):
        RS.enviar_a_cozinha(env, rid)
        return rid

    return _painel_apos(request, f, "Itens enviados à cozinha.")


@router.post("/restaurante/mapa/item/{lid}/entregar", response_class=HTMLResponse)
def salao_entregar(request: Request, lid: uuid.UUID):
    def f(env):
        linha = RS.mover_item(env, lid, "entregar")
        return linha.comanda_id

    return _painel_apos(request, f, "Item entregue.")


@router.post("/restaurante/mapa/comanda/{rid}/entregar-prontos", response_class=HTMLResponse)
def salao_entregar_prontos(request: Request, rid: uuid.UUID):
    """Garçom levou a bandeja inteira: marca como entregue tudo que a cozinha já deixou pronto."""
    def f(env):
        prontos = env["rest.comanda_item"].search(Filter.and_(Filter.eq("comanda_id", rid), Filter.eq("estado", "pronto")), limit=500)
        if not prontos:
            raise RestauranteErro("Nenhum item pronto para entregar.")
        for i in prontos:
            RS.mover_item(env, i.id, "entregar")
        return rid

    return _painel_apos(request, f, "Itens prontos entregues.")


@router.get("/restaurante/mapa/comanda/{rid}/fechar", response_class=HTMLResponse)
def salao_fechar_modal(request: Request, rid: uuid.UUID, dividir: int = 0):
    """Modal "Fechar conta": formas de pagamento, taxa, divisão, conferência e a finalização do fluxo atual."""
    env_of, friendly_error, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            d = _dados_fechar(env, rid, dividir)
    except Exception as exc:  # noqa: BLE001
        return _fragmento(request, ctx, "restaurante_salao_fechar.html", d=None, erro=_erro_txt(exc, friendly_error))
    return _fragmento(request, ctx, "restaurante_salao_fechar.html", d=d)


def _modal_apos(request, rid, fn, ok, dividir: int = 0, forma: str = ""):
    env_of, friendly_error, load_context, _render, _toast = _web()
    ctx = load_context(request)
    msg, erro = None, None
    try:
        with env_of(ctx) as env:
            r = fn(env)
        msg = ok(r) if callable(ok) else ok
    except Exception as exc:  # noqa: BLE001
        erro = _erro_txt(exc, friendly_error)
    try:
        with env_of(ctx) as env:
            d = _dados_fechar(env, rid, dividir, forma_escolhida=forma)
    except Exception as exc:  # noqa: BLE001
        d, erro = None, _erro_txt(exc, friendly_error)
    return _fragmento(request, ctx, "restaurante_salao_fechar.html", d=d, ok=msg, erro=erro)


@router.post("/restaurante/mapa/comanda/{rid}/pagar", response_class=HTMLResponse)
def salao_pagar(request: Request, rid: uuid.UUID, forma: str = Form("dinheiro"), valor: str = Form("0"),
                recebido: str = Form(""), pessoa: str = Form(""), chave: str = Form(""), dividir: int = Form(0)):
    """Registra um pagamento (pagamento misto = vários). No dinheiro, o troco sai do valor recebido."""
    def f(env):
        v = _num(valor)
        troco = Decimal("0")
        if forma == "dinheiro" and str(recebido).strip():
            rec = _num(recebido)
            if rec < v:
                raise RestauranteErro("O valor recebido é menor que o valor a registrar.")
            troco = rec - v
        CT.registrar_pagamento(env, rid, forma, v, pessoa=pessoa.strip(), client_request_id=chave.strip() or None)
        return troco

    def ok(troco):
        from ..formato import reais

        return "Pagamento registrado." + (f" Troco: {reais(troco)}." if troco > 0 else "")

    return _modal_apos(request, rid, f, ok, dividir, forma=forma)


@router.post("/restaurante/mapa/comanda/{rid}/taxa", response_class=HTMLResponse)
def salao_taxa(request: Request, rid: uuid.UUID, taxa: str = Form("0")):
    return _modal_apos(request, rid, lambda env: CT.definir_taxa(env, rid, _num(taxa)), "Taxa de serviço atualizada.")


@router.post("/restaurante/mapa/comanda/{rid}/pix/{pid}/verificar", response_class=HTMLResponse)
def salao_pix_verificar(request: Request, rid: uuid.UUID, pid: uuid.UUID):
    def f(env):
        if not CT.confirmar_pix(env, pid):
            raise RestauranteErro("O Pix ainda não foi pago.")

    return _modal_apos(request, rid, f, "Pix confirmado.")


@router.post("/restaurante/mapa/comanda/{rid}/pagamento/{pid}/cancelar", response_class=HTMLResponse)
def salao_pagamento_cancelar(request: Request, rid: uuid.UUID, pid: uuid.UUID):
    return _modal_apos(request, rid, lambda env: CT.cancelar_pagamento(env, pid), "Pagamento cancelado.")


@router.post("/restaurante/mapa/comanda/{rid}/finalizar", response_class=HTMLResponse)
def salao_finalizar(request: Request, rid: uuid.UUID):
    """Fecha pela regra de sempre (RS.fechar_comanda): fatura e NFC-e saem no fluxo atual (ao_fechar)."""
    def f(env):
        RS.fechar_comanda(env, rid)
        c = env["rest.comanda"].browse([rid])
        mesa = env["rest.mesa"].browse([c.mesa_id]) if c and c.mesa_id else None
        if mesa and mesa.chamado_em:            # conta paga: o "pediu a conta" da mesa foi atendido
            PN.atender_chamado(env, mesa.id)

    return _modal_apos(request, rid, f, "Conta fechada.")


@router.get("/restaurante/catalogo", response_class=HTMLResponse)
def catalogo_pagina(request: Request):
    """Categorias do catálogo com quantos produtos já estão no cardápio: dali se traz os pratos."""
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    from ..addons.mooduo_pos_restaurant import catalogo as CT

    with env_of(ctx) as env:
        resumo = CT.resumo_do_catalogo(env)
    return render(request, "restaurante_catalogo.html", ctx, resumo=resumo)


@router.post("/restaurante/catalogo/trazer")
async def catalogo_trazer(request: Request):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    marcadas = form.getlist("cat")
    from ..addons.mooduo_pos_restaurant import catalogo as CT

    try:
        if not marcadas:
            raise RestauranteErro("Marque ao menos uma categoria.")
        ids = [uuid.UUID(c) for c in marcadas if c != "sem"]
        with env_of(ctx) as env:
            n = CT.trazer_do_catalogo(env, ids, sem_categoria="sem" in marcadas)
        toast(request, "success", f"{n} prato(s) trazido(s) do catálogo." if n else "Nada novo para trazer: tudo dessas categorias já está no cardápio.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse("/restaurante/catalogo", status_code=303)
    return RedirectResponse("/restaurante/itens", status_code=303)


@router.get("/restaurante/mapa/mesa/{mid}/mover", response_class=HTMLResponse)
def mover_pagina(request: Request, mid: uuid.UUID):
    """Escolher para onde vai a mesa: mover, juntar contas, trocar de mesa, trocar de lugar no mapa ou dividir a conta."""
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        areas = SL.mapa_por_area(env)
        todas = {m["id"]: m for a in areas for m in a["mesas"]}
        origem = todas.get(mid)
        if not origem:
            toast(request, "error", "Mesa não encontrada.")
            return RedirectResponse("/restaurante/mapa", status_code=303)
        itens = []
        if origem["comanda_id"]:
            itens = [{"id": i.id, "descricao": i.descricao, "quantidade": i.quantidade, "subtotal": i.subtotal, "estado": i.estado}
                     for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", origem["comanda_id"]), order="sequencia, id", limit=500)
                     if i.estado != "cancelado"]
    return render(request, "restaurante_mover.html", ctx, origem=origem, areas=areas, itens=itens)


@router.post("/restaurante/mapa/mesa/{mid}/mover")
async def mover_mesa(request: Request, mid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    acao = str(form.get("acao") or "")
    try:
        modo, _, destino = acao.partition("|")
        destino_id = uuid.UUID(destino)
        itens = [uuid.UUID(v) for v in form.getlist("item")]
        from ..addons.mooduo_pos_restaurant import migracao as MG

        with env_of(ctx) as env:
            origem = env["rest.mesa"].browse([mid])
            alvo = env["rest.mesa"].browse([destino_id])
            if itens:                                          # com itens marcados, só eles vão (dividir a conta)
                c = SL.comanda_aberta_da_mesa(env, mid)
                if not c:
                    raise RestauranteErro("Esta mesa não tem comanda aberta.")
                MG.mover_itens(env, c.id, itens, destino_id)
                msg = f"{len(itens)} item(ns) levado(s) da {origem.nome} para a {alvo.nome}."
            else:
                aplicado, _c = MG.migrar_mesa(env, mid, destino_id, modo or "auto")
                msg = {"mover": f"Comanda da {origem.nome} agora está na {alvo.nome}.",
                       "juntar": f"Contas da {origem.nome} e da {alvo.nome} juntadas na {alvo.nome}.",
                       "trocar": f"{origem.nome} e {alvo.nome} trocaram de comanda.",
                       "lugar": f"{origem.nome} e {alvo.nome} trocaram de lugar no mapa."}[aplicado]
        toast(request, "success", msg)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse(f"/restaurante/mapa/mesa/{mid}/mover", status_code=303)
    return RedirectResponse("/restaurante/mapa", status_code=303)


@router.post("/restaurante/mapa/gerar")
def mapa_gerar(request: Request, quantidade: int = Form(1), prefixo: str = Form("Mesa"), lugares: int = Form(4),
               por_fileira: int = Form(6), area: str = Form(""), nova_area: str = Form("")):
    """Gera várias mesas de uma vez: numeradas em sequência e já posicionadas no mapa."""
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            criadas = SL.gerar_mesas(env, quantidade, prefixo, lugares, por_fileira,
                                     area_id=uuid.UUID(area) if area and area != "__nova" else None,
                                     nova_area=nova_area if (area == "__nova" or not area) else "")
        toast(request, "success", f"{len(criadas)} mesa(s) criada(s): {criadas[0].nome}" + (f" a {criadas[-1].nome}" if len(criadas) > 1 else "") + ".")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
    return RedirectResponse("/restaurante/mapa", status_code=303)


@router.post("/restaurante/mapa/mesa/{mid}/abrir")
def mapa_abrir(request: Request, mid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            comanda = SL.abrir_mesa(env, mid)
            destino = f"/restaurante/{comanda.id}/lancar"
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse("/restaurante/mapa", status_code=303)
    return RedirectResponse(destino, status_code=303)


@router.post("/restaurante/mesas/{mid}/novo-codigo")
def mesa_novo_codigo(request: Request, mid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            SL.novo_codigo(env, mid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse("/restaurante/mesas", status_code=303)
    toast(request, "success", "Novo QR gerado. Imprima de novo.")
    return RedirectResponse(f"/restaurante/qr-das-mesas?mesa={mid}", status_code=303)


def _svg_qr(url: str) -> bytes:
    import io

    import qrcode
    import qrcode.image.svg

    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2).save(buf)
    return buf.getvalue()


@router.get("/restaurante/qr/mesa/{mid}.svg")
def mesa_qr_svg(request: Request, mid: uuid.UUID):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        mesa = env["rest.mesa"].browse([mid])
        if not mesa or not mesa.token:
            return Response("Mesa não encontrada", status_code=404)
        url = SL.url_da_mesa(env, mesa, str(request.base_url))
    return Response(_svg_qr(url), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/restaurante/qr-das-mesas", response_class=HTMLResponse)
def qr_das_mesas(request: Request, mesa: uuid.UUID | None = None):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        dom = Filter.eq("ativo", True) if not mesa else Filter.and_(Filter.eq("ativo", True), Filter.eq("id", mesa))
        mesas = [{"id": m.id, "nome": m.nome, "url": SL.url_da_mesa(env, m, str(request.base_url))}
                 for m in env["rest.mesa"].search(dom, order="nome", limit=500)]
        empresa = env["core.company"].browse([env.company_id])
        nome = empresa.nome_fantasia or empresa.razao_social
        aceita = bool(SL._cfg(env, "pedido_pelo_cliente"))
    return render(request, "restaurante_qr.html", ctx, mesas=mesas, empresa=nome, aceita=aceita)


# ------------------------------------------------------------------ página pública da mesa (QR)
def _publica(cid: uuid.UUID):
    return db.pooled_env(user_id=None, company_id=cid, company_ids=[cid])


# Kanban "Meus pedidos" no tablet: cada etapa da cozinha cai numa coluna.
COLUNAS_PEDIDO = (("Aguardando o garçom", ("Aguardando o garçom",)),
                  ("Na cozinha", ("Enviado à cozinha", "Preparando")),
                  ("Pronto ou entregue", ("Pronto", "Entregue")))


def _colunas_pedidos(pedidos):
    return [(titulo, [p for p in pedidos if p["situacao"] in etapas]) for titulo, etapas in COLUNAS_PEDIDO]


def _pagina_mesa(request, cid, codigo, env, mesa, erro=None, aviso=None):
    from .app import render

    empresa = env["core.company"].browse([cid])
    pedidos = SL.pedidos_da_mesa(env, mesa)
    return render(request, "restaurante_mesa_publica.html", None, empresa=empresa.nome_fantasia or empresa.razao_social,
                  mesa=mesa.nome, cid=cid, codigo=codigo, categorias=SL.cardapio_disponivel(env), cat_fotos=SL.fotos_das_categorias(env),
                  pedidos=pedidos, colunas=_colunas_pedidos(pedidos), aceita=bool(SL._cfg(env, "pedido_pelo_cliente")), erro=erro,
                  aviso=aviso, descanso=_descanso(env, empresa), promocoes=_promocoes_ativas(env),
                  tem_logo=bool(empresa.logo))


def _descanso(env, empresa) -> int:
    """Segundos sem toque até a tela de descanso. 0 desliga. Valor inválido cai no padrão de 60."""
    valor = SL._cfg(env, "descanso_segundos")
    try:
        return max(0, min(3600, int(60 if valor is None else valor)))
    except (TypeError, ValueError):
        return 60


def _promocoes_ativas(env) -> list[dict]:
    """Promoções ativas e dentro da validade, na ordem cadastrada. A imagem só é lida pela rota pública."""
    from zoneinfo import ZoneInfo

    from mooduo import clock

    hoje = clock.now().astimezone(ZoneInfo("America/Manaus")).date()
    lista = []
    for p in env["rest.promocao"].search(Filter.eq("ativo", True), order="sequencia, titulo", limit=30):
        if p.valido_ate and p.valido_ate < hoje:
            continue
        lista.append({"id": p.id, "titulo": p.titulo, "texto": p.texto or "", "tem_imagem": bool(p.imagem)})
    return lista


def _tipo_imagem(dados: bytes) -> str:
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


@router.get("/m/{cid}/{codigo}/promocao/{pid}/imagem")
def imagem_promocao_publica(cid: uuid.UUID, codigo: str, pid: uuid.UUID):
    with _publica(cid) as env:
        if not SL.mesa_por_codigo(env, codigo):
            return Response(status_code=404)
        p = env["rest.promocao"].browse([pid])
        if not p or not p.ativo or not p.imagem:
            return Response(status_code=404)
        dados = bytes(p.imagem)
        return Response(content=dados, media_type=_tipo_imagem(dados), headers={"Cache-Control": "public, max-age=300"})


@router.get("/m/{cid}/{codigo}/logo")
def logo_publica(cid: uuid.UUID, codigo: str):
    with _publica(cid) as env:
        if not SL.mesa_por_codigo(env, codigo):
            return Response(status_code=404)
        empresa = env["core.company"].browse([cid])
        if not empresa or not empresa.logo:
            return Response(status_code=404)
        dados = bytes(empresa.logo)
        return Response(content=dados, media_type=_tipo_imagem(dados), headers={"Cache-Control": "public, max-age=300"})


@router.get("/m/{cid}/{codigo}", response_class=HTMLResponse)
def mesa_publica(request: Request, cid: uuid.UUID, codigo: str):
    with _publica(cid) as env:
        mesa = SL.mesa_por_codigo(env, codigo)
        if not mesa:
            return HTMLResponse("<h1>QR não encontrado</h1><p>Peça ajuda ao garçom.</p>", status_code=404)
        return _pagina_mesa(request, cid, codigo, env, mesa, aviso=("Pedido enviado! Aguarde o garçom confirmar." if request.query_params.get("ok")
                                    else {"garcom": "O garçom foi avisado e já vem.", "conta": "Pedimos a conta ao garçom."}.get(
                                        request.query_params.get("chamado"))))


@router.post("/m/{cid}/{codigo}/pedir", response_class=HTMLResponse)
async def mesa_pedir(request: Request, cid: uuid.UUID, codigo: str):
    form = await request.form()
    try:
        iid = uuid.UUID(str(form.get("item_id")))
        mods = [uuid.UUID(v) for v in form.getlist("mod")]
    except (ValueError, TypeError):
        iid, mods = None, []
    with _publica(cid) as env:
        mesa = SL.mesa_por_codigo(env, codigo)
        if not mesa:
            return HTMLResponse("<h1>QR não encontrado</h1><p>Peça ajuda ao garçom.</p>", status_code=404)
        try:
            if not iid:
                raise RestauranteErro("Escolha um item.")
            SL.pedido_do_cliente(env, mesa, iid, quantidade=form.get("quantidade") or "1", modificadores=mods,
                                 observacao=str(form.get("observacao") or ""))
        except RestauranteErro as exc:
            return _pagina_mesa(request, cid, codigo, env, mesa, erro=str(exc))
    return RedirectResponse(f"/m/{cid}/{codigo}?ok=1", status_code=303)


# ------------------------------------------------------------------ iFood
@router.get("/restaurante/delivery", response_class=HTMLResponse)
@router.get("/restaurante/ifood", response_class=HTMLResponse)
def ifood_pagina(request: Request, pedido: uuid.UUID | None = None):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    from ..addons.mooduo_settings.models import get_value

    with env_of(ctx) as env:
        ifood_ligado = bool(get_value(env, "restaurante.ifood_ativo"))
        dm_ligado = bool(get_value(env, "restaurante.dmuch_ativo"))
        ligado = ifood_ligado or dm_ligado
        agora = clock_now()
        pedidos = []
        for p in env["rest.ifood_pedido"].search(Filter.eq("id", pedido) if pedido else Filter.TRUE,
                                             order="recebido_em desc", limit=100):
            falta = int((p.confirmar_ate - agora).total_seconds() // 60) if p.estado == "PLACED" and p.confirmar_ate else None
            pedidos.append({"id": p.id, "numero": p.display_id, "estado": p.estado, "tipo": p.tipo, "cliente": p.cliente_nome or "",
                            "telefone": p.telefone or "", "endereco": p.endereco or "", "obs": p.observacao or "",
                            "total": p.total_ifood, "itens": p.total_itens, "online": p.pago_online, "cobrar": p.a_cobrar,
                            "taxa": p.taxa_entrega, "sem_codigo": p.sem_codigo, "erro": p.erro or "",
                            "comanda_id": p.comanda_id, "entrega_propria": p.entregue_por == "MERCHANT",
                            "minutos": falta, "recebido": p.recebido_em, "canal": p.canal or "ifood",
                            "recusavel": p.canal == "dmuch" and p.estado == "PLACED"})
    return render(request, "restaurante_ifood.html", ctx, pedidos=pedidos, ligado=ligado, dm_ligado=dm_ligado,
                  ifood_ligado=ifood_ligado)


def clock_now():
    from .. import clock

    return clock.now()


def _acao_ifood(request: Request, fn, ok: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            fn(env)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
        return RedirectResponse("/restaurante/delivery", status_code=303)
    toast(request, "success", ok)
    return RedirectResponse("/restaurante/delivery", status_code=303)


@router.post("/restaurante/ifood/sincronizar")
def ifood_sincronizar(request: Request):
    def f(env):
        from ..addons.mooduo_settings.models import get_value

        erros = []
        if get_value(env, "restaurante.ifood_ativo"):
            try:
                IF.sincronizar(env)
            except RestauranteErro as exc:
                erros.append(f"iFood: {exc}")
        if get_value(env, "restaurante.dmuch_ativo"):
            try:
                DM.sincronizar(env)
            except RestauranteErro as exc:
                erros.append(f"Delivery Much: {exc}")
        if erros:
            raise RestauranteErro(" | ".join(erros))

    return _acao_ifood(request, f, "Pedidos de delivery atualizados.")


@router.post("/restaurante/ifood/{pid}/aceitar")
def ifood_aceitar(request: Request, pid: uuid.UUID):
    return _acao_ifood(request, lambda env: IF.aceitar(env, pid), "Pedido confirmado e enviado à cozinha.")


@router.post("/restaurante/ifood/{pid}/pronto")
def ifood_pronto(request: Request, pid: uuid.UUID):
    return _acao_ifood(request, lambda env: IF.avisar_pronto(env, pid), "iFood avisado: pedido pronto.")


@router.post("/restaurante/ifood/{pid}/despachar")
def ifood_despachar(request: Request, pid: uuid.UUID):
    return _acao_ifood(request, lambda env: IF.despachar(env, pid), "Pedido despachado.")


# ------------------------------------------------------------------ terminal com fila local (offline)
@router.get("/restaurante/terminal", response_class=HTMLResponse)
def terminal_pagina(request: Request):
    _env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    return render(request, "restaurante_terminal.html", ctx)


@router.get("/restaurante/terminal/dados")
def terminal_dados(request: Request):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        return JSONResponse(TM.dados_do_terminal(env), headers={"Cache-Control": "no-store"})


@router.post("/restaurante/terminal/lote")
async def terminal_lote(request: Request):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        corpo = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "erro": "Corpo inválido."}, status_code=400)
    try:
        with env_of(ctx) as env:
            resultados = TM.aplicar_lote(env, (corpo or {}).get("operacoes"))
    except RestauranteErro as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=400)
    return {"ok": True, "resultados": resultados}


_SW = """/* Terminal do restaurante: guarda a tela e os dados para abrir sem conexão. Só GET; os envios ficam na fila do aparelho. */
const CACHE = 'mooduo-terminal-v4';
const ARQUIVOS = ['/restaurante/terminal', '/restaurante/terminal/dados', '/static/restaurante.css', '/static/restaurante_terminal.js'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(ARQUIVOS.map((u) => c.add(u).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith('/restaurante/foto/') || url.pathname.startsWith('/restaurante/categoria-foto/')) {            // foto do prato: o que já foi visto abre sem rede
    e.respondWith(caches.match(req).then((c) => c || fetch(req).then((r) => {
      if (r && r.ok) { const copia = r.clone(); caches.open(CACHE).then((x) => x.put(req, copia)); }
      return r;
    })));
    return;
  }
  if (!ARQUIVOS.includes(url.pathname)) return;
  e.respondWith(fetch(req).then((r) => {
    if (r && r.ok) { const copia = r.clone(); caches.open(CACHE).then((c) => c.put(req, copia)); }
    return r;
  }).catch(() => caches.match(req)));
});
"""


@router.api_route("/restaurante/terminal-sw.js", methods=["GET", "HEAD"])
def terminal_sw():
    return Response(_SW, media_type="application/javascript",
                    headers={"Service-Worker-Allowed": "/restaurante/", "Cache-Control": "no-cache"})


@router.post("/restaurante/ifood/{pid}/recusar")
def delivery_recusar(request: Request, pid: uuid.UUID, motivo: str = Form("")):
    return _acao_ifood(request, lambda env: DM.recusar(env, pid, motivo), "Pedido recusado.")


@router.post("/restaurante/dmuch/loja/{estado}")
def dmuch_loja(request: Request, estado: str):
    if estado not in ("online", "offline"):
        return RedirectResponse("/restaurante/delivery", status_code=303)
    return _acao_ifood(request, lambda env: DM.loja_aberta(env, estado == "online"),
                       "Loja aberta na Delivery Much (aparece online em até 2 minutos)." if estado == "online"
                       else "Loja fechada na Delivery Much (aparece offline em até 2 minutos).")


@router.post("/restaurante/dmuch/tempos")
def dmuch_tempos(request: Request, entrega: str = Form(""), retirada: str = Form("")):
    return _acao_ifood(request, lambda env: DM.alterar_tempos(env, entrega, retirada),
                       "Tempos médios enviados (aparecem em até 2 minutos).")


# ------------------------------------------------------------------ fotos do prato
def botoes_item(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"/restaurante/itens/{rec.id}/fotos", "label": "Fotos do prato", "method": "get", "primary": True}]


CONFIG["rest.item"]["flow_buttons"] = botoes_item


def _resposta_foto(dados: bytes | None):
    if not dados:
        return Response(status_code=404)
    return Response(dados, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800",
                                                              "X-Content-Type-Options": "nosniff"})


@router.get("/restaurante/categoria-foto/{catid}")
def foto_da_categoria(request: Request, catid: uuid.UUID):
    """Foto da categoria do catálogo para as telas da equipe (terminal do garçom)."""
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        dados = MD.foto_da_categoria(env, catid)
    return _resposta_foto(dados)


@router.get("/restaurante/foto/{iid}/{slot}")
def foto_do_prato(request: Request, iid: uuid.UUID, slot: str, t: int = 0):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        dados = MD.ler_foto(env, iid, slot, bool(t))
    return _resposta_foto(dados)


@router.get("/restaurante/itens/{iid}/fotos", response_class=HTMLResponse)
def fotos_pagina(request: Request, iid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        item = env["rest.item"].browse([iid])
        if not item:
            toast(request, "error", "Item do cardápio não encontrado.")
            return RedirectResponse("/restaurante/itens", status_code=303)
        tem = MD.fotos_do_item(env, iid)
        m = MD._linha(env, iid, False)
        versao = int(m.atualizado_em.timestamp()) if m and m.atualizado_em else 0
        info = {"id": item.id, "nome": item.nome}
    slots = [{"chave": k, "rotulo": rot, "tem": tem[k], "interna": k not in MD.SLOTS_PUBLICOS} for k, rot in MD.SLOTS.items()]
    return render(request, "restaurante_fotos.html", ctx, item=info, slots=slots, versao=versao)


@router.post("/restaurante/itens/{iid}/fotos/{slot}")
async def foto_enviar(request: Request, iid: uuid.UUID, slot: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    arq = form.get("foto")
    dados = await arq.read() if hasattr(arq, "read") else b""
    try:
        with env_of(ctx) as env:
            MD.salvar_foto(env, iid, slot, dados)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
    else:
        toast(request, "success", "Foto salva.")
    return RedirectResponse(f"/restaurante/itens/{iid}/fotos", status_code=303)


@router.post("/restaurante/itens/{iid}/fotos/{slot}/remover")
def foto_remover(request: Request, iid: uuid.UUID, slot: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            MD.remover_foto(env, iid, slot)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
    else:
        toast(request, "success", "Foto removida.")
    return RedirectResponse(f"/restaurante/itens/{iid}/fotos", status_code=303)


# ------------------------------------------------------------------ painel, caixa e gerente
@router.get("/restaurante/painel", response_class=HTMLResponse)
def painel_pagina(request: Request):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        numeros = PN.painel(env)
        chamados = PN.chamados(env)
        agora = clock_now()
        for c in chamados:
            c["minutos"] = int((agora - c["desde"]).total_seconds() // 60) if c["desde"] else 0
        grupos = NAV.grupos_visiveis(NAV.papeis_do_usuario(env), sem=("painel",))     # a central de acessos: tudo que o papel usa
    return render(request, "restaurante_painel.html", ctx, n=numeros, chamados=chamados, grupos=grupos)


@router.get("/restaurante/caixa", response_class=HTMLResponse)
def caixa_pagina(request: Request):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        fila = PN.fila_caixa(env)
        resumo = PN.resumo_caixa(env, PN.inicio_do_periodo(1))
        pode_gerencia = NAV.pode_gerencia(NAV.papeis_do_usuario(env))
    a_receber = sum((f["restante"] for f in fila), Decimal("0"))
    def detalhe(recorte, chave=""):
        lista = painel_lista_origem.url_comandas(1, recorte, chave)
        return lista or ("/restaurante/caixa/detalhe?" + urlencode({"recorte": recorte, "chave": chave}))

    return render(request, "restaurante_caixa.html", ctx, fila=fila, resumo=resumo, a_receber=a_receber,
                  pode_gerencia=pode_gerencia, detalhe=detalhe)


@router.get("/restaurante/caixa/detalhe", response_class=HTMLResponse)
def caixa_detalhe(request: Request, recorte: str, chave: str = "", offset: int = 0):
    if recorte not in ("caixa", "vendas", "ticket") or len(chave) > 500:
        raise HTTPException(404)
    return _restaurante_detalhe(request, recorte, 1, chave, offset, gerente=False)


@router.post("/restaurante/caixa/{rid}/fechar")
def caixa_fechar(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            RS.fechar_comanda(env, rid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
    else:
        toast(request, "success", "Comanda fechada.")
    return RedirectResponse("/restaurante/caixa", status_code=303)


@router.get("/restaurante/gerente", response_class=HTMLResponse)
def gerente_pagina(request: Request, dias: int = 1):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    dias = dias if dias in (1, 7, 30) else 1
    with env_of(ctx) as env:
        if not (ctx["user"].get("is_admin") or env.acesso.tem_grupo(NAV.CATEGORIA, "Gerente")):
            toast(request, "error", "Os números da gerência são do Gerente e de quem administra a empresa.")
            return RedirectResponse("/restaurante/painel", status_code=303)
        d = PN.indicadores(env, dias)
    def detalhe(recorte, chave=""):
        lista = painel_lista_origem.url_comandas(dias, recorte, chave)
        return lista or ("/restaurante/gerente/detalhe?" + urlencode({"dias": dias, "recorte": recorte, "chave": chave}))

    return render(request, "restaurante_gerente.html", ctx, d=d, dias=dias, detalhe=detalhe)


@router.get("/restaurante/gerente/detalhe", response_class=HTMLResponse)
def gerente_detalhe(request: Request, recorte: str, dias: int = 1, chave: str = "", offset: int = 0):
    return _restaurante_detalhe(request, recorte, dias, chave, offset, gerente=True)


def _restaurante_detalhe(request, recorte, dias, chave, offset, *, gerente):
    from .app import url_with

    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    if recorte not in PN.DETALHES or dias not in (1, 7, 30) or len(chave) > 500:
        raise HTTPException(404)
    with env_of(ctx) as env:
        if gerente and not (ctx["user"].get("is_admin") or env.acesso.tem_grupo(NAV.CATEGORIA, "Gerente")):
            raise HTTPException(403)
        papeis = NAV.papeis_do_usuario(env)
        if not gerente and papeis is not None and not ({"Caixa", "Gerente"} & papeis):
            raise HTTPException(403)
        inicio = PN.inicio_do_periodo(dias)
        if gerente:
            d = PN.indicadores(env, dias, recorte=recorte, chave=chave)
            registros = d["registros"]
        elif recorte == "caixa":
            caixa = PN.resumo_caixa(env, inicio, detalhe=True)
            registros = [{"rotulo": forma, "href": f"/restaurante/{cid}", "data": quando,
                          "valor": valor, "qtd": None}
                         for forma, cid, quando, valor in caixa["registros"] if not chave or chave == forma]
        else:
            filtro = Filter.and_(Filter.eq("estado", "fechada"), Filter.ge("fechada_em", inicio))
            registros = [{"rotulo": c.nome, "href": f"/restaurante/{c.id}", "data": c.fechada_em,
                          "valor": c.total, "qtd": None}
                         for c in env["rest.comanda"].search(filtro, limit=5000)]
    pagina = 50
    offset = max(0, min(offset, ((len(registros) - 1) // pagina) * pagina)) if registros else 0
    return render(request, "restaurante_gerente_detalhe.html", ctx, dias=dias, chave=chave,
                  titulo=PN.DETALHES[recorte], inicio=inicio, registros=registros[offset:offset + pagina],
                  volta="Gerência" if gerente else "Caixa", volta_url=f"/restaurante/gerente?dias={dias}" if gerente else "/restaurante/caixa",
                  quantidade=len(registros), anterior=url_with(request, offset=max(offset - pagina, 0)) if offset else None,
                  proxima=url_with(request, offset=offset + pagina) if offset + pagina < len(registros) else None)


@router.post("/restaurante/mapa/mesa/{mid}/atendido")
def mesa_atendida(request: Request, mid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            PN.atender_chamado(env, mid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, RestauranteErro) else friendly_error(exc))
    return RedirectResponse(request.headers.get("referer") or "/restaurante/mapa", status_code=303)


# ------------------------------------------------------------------ cliente (QR): foto e chamado
@router.get("/m/{cid}/{codigo}/categoria/{catid}")
def foto_categoria_publica(cid: uuid.UUID, codigo: str, catid: uuid.UUID):
    with _publica(cid) as env:
        if not SL.mesa_por_codigo(env, codigo):
            return Response(status_code=404)
        return _resposta_foto(MD.foto_da_categoria(env, catid))


@router.get("/m/{cid}/{codigo}/foto/{iid}/{slot}")
def foto_publica(cid: uuid.UUID, codigo: str, iid: uuid.UUID, slot: str, t: int = 0):
    if slot not in MD.SLOTS_PUBLICOS:                       # a foto da montagem é só da cozinha
        return Response(status_code=404)
    with _publica(cid) as env:
        if not SL.mesa_por_codigo(env, codigo):
            return Response(status_code=404)
        item = env["rest.item"].browse([iid])
        if not item or not item.ativo:
            return Response(status_code=404)
        return _resposta_foto(MD.ler_foto(env, iid, slot, bool(t)))


@router.post("/m/{cid}/{codigo}/pedir-lote")
async def mesa_pedir_lote(request: Request, cid: uuid.UUID, codigo: str):
    """Carrinho do cliente (tablet da mesa): envia os itens em ordem. Para no primeiro recusado e diz quantos já entraram."""
    try:
        corpo = await request.json()
    except ValueError:
        corpo = None
    itens = corpo.get("itens") if isinstance(corpo, dict) else None
    if not isinstance(itens, list) or not itens or len(itens) > 30:
        return JSONResponse({"ok": False, "enviados": 0, "erro": "Monte o pedido antes de enviar (até 30 itens)."}, status_code=400)
    enviados = 0
    with _publica(cid) as env:
        mesa = SL.mesa_por_codigo(env, codigo)
        if not mesa:
            return JSONResponse({"ok": False, "enviados": 0, "erro": "QR não encontrado. Peça ajuda ao garçom."}, status_code=404)
        for linha in itens:
            try:
                SL.pedido_do_cliente(env, mesa, uuid.UUID(str(linha.get("item_id"))),
                                     quantidade=str(linha.get("quantidade") or "1"),
                                     modificadores=[uuid.UUID(str(m)) for m in (linha.get("mod") or [])],
                                     observacao=str(linha.get("observacao") or ""))
            except RestauranteErro as exc:
                return JSONResponse({"ok": False, "enviados": enviados, "erro": str(exc)}, status_code=422)
            except (ValueError, TypeError, AttributeError):
                return JSONResponse({"ok": False, "enviados": enviados, "erro": "Um dos itens não é válido. Refaça o pedido."},
                                    status_code=422)
            enviados += 1
    return JSONResponse({"ok": True, "enviados": enviados})


@router.post("/m/{cid}/{codigo}/chamar", response_class=HTMLResponse)
async def mesa_chamar(request: Request, cid: uuid.UUID, codigo: str):
    form = await request.form()
    motivo = "conta" if form.get("motivo") == "conta" else "garcom"
    with _publica(cid) as env:
        mesa = SL.mesa_por_codigo(env, codigo)
        if not mesa:
            return HTMLResponse("<h1>QR não encontrado</h1><p>Peça ajuda ao garçom.</p>", status_code=404)
        try:
            PN.chamar_garcom(env, mesa, motivo)
        except RestauranteErro as exc:
            return _pagina_mesa(request, cid, codigo, env, mesa, erro=str(exc))
    return RedirectResponse(f"/m/{cid}/{codigo}?chamado={motivo}", status_code=303)


@router.api_route("/restaurante/manifest.webmanifest", methods=["GET", "HEAD"])
def manifesto():
    import json

    corpo = {"name": "Mooduo Restaurante", "short_name": "Restaurante", "start_url": "/restaurante/painel", "scope": "/restaurante/",
             "display": "standalone", "orientation": "any", "background_color": "#F5F5F7", "theme_color": "#0b6b57",
             "icons": [{"src": "/static/mooduo-icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}]}
    return Response(json.dumps(corpo), media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=3600"})
