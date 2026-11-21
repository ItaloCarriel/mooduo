"""Restaurante: lançar itens na comanda, enviar à cozinha e a tela da cozinha (KDS) com WebSocket."""

from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, Form, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import db
from ..addons.mooduo_pos_restaurant import servico as RS
from ..addons.mooduo_pos_restaurant.servico import RestauranteErro
from ..orm import Filter
from .records import CONFIG

router = APIRouter()
ESTACOES = [("todas", "Todas"), ("cozinha", "Cozinha"), ("bar", "Bar"), ("sobremesa", "Sobremesa")]


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


# ------------------------------------------------------------------ botões da comanda
def botoes(rec) -> list[dict]:
    if not rec or not rec.id or rec.estado != "aberta":
        return []
    base = f"/restaurante/{rec.id}"
    return [
        {"url": base + "/lancar", "label": "Lançar itens", "method": "get", "primary": True},
        {"url": base + "/enviar", "label": "Enviar à cozinha"},
        {"url": base + "/fechar", "label": "Fechar comanda",
         "confirm": "Só fecha se todos os itens já foram entregues.", "confirm_title": "Fechar a comanda?"},
        {"url": base + "/cancelar", "label": "Cancelar",
         "confirm": "A comanda e os itens ainda não preparados são cancelados e a mesa fica livre.",
         "confirm_title": "Cancelar esta comanda?"},
        {"url": "/restaurante/kds", "label": "Tela da cozinha", "method": "get"},
    ]


CONFIG["rest.comanda"]["flow_buttons"] = botoes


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
        cats = {c.id: c.nome for c in env["rest.categoria"].search(Filter.eq("ativo", True), order="sequencia, nome", limit=200)}
        itens = []
        for it in env["rest.item"].search(Filter.eq("ativo", True), order="nome", limit=500):
            if not RS.item_disponivel_agora(it):
                continue
            grupos = []
            for lig in env["rest.item_grupo"].search(Filter.eq("item_id", it.id), order="sequencia, id", limit=50):
                g = env["rest.grupo_mod"].browse([lig.grupo_id])
                if not g.ativo:
                    continue
                ops = [{"id": m.id, "nome": m.nome, "extra": m.preco_extra}
                       for m in env["rest.modificador"].search(Filter.and_(Filter.eq("grupo_id", g.id), Filter.eq("ativo", True)),
                                                               order="sequencia, nome", limit=100)]
                grupos.append({"id": g.id, "nome": g.nome, "minimo": g.minimo, "maximo": g.maximo, "opcoes": ops})
            itens.append({"id": it.id, "nome": it.nome, "preco": it.preco, "descricao": it.descricao or "",
                          "categoria": cats.get(it.categoria_id, "Sem categoria"), "grupos": grupos})
        ordem = list(dict.fromkeys(list(cats.values()) + ["Sem categoria"]))
        por_cat = [(c, [i for i in itens if i["categoria"] == c]) for c in ordem]
        por_cat = [(c, l) for c, l in por_cat if l]
        lancados = [{"id": i.id, "descricao": i.descricao, "quantidade": i.quantidade, "subtotal": i.subtotal,
                     "estado": i.estado, "mods": [m["nome"] for m in (i.modificadores or [])]}
                    for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", rid), order="sequencia, id", limit=500)]
        info = {"id": comanda.id, "nome": comanda.nome, "total": comanda.total}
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
