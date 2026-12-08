"""Cadastro dos caixas do PDV, com o computador que opera cada um (PDV › Caixas).

* ``/pdv/caixas``: lista e formulário do caixa (número, série da NFC-e, computador, balança, impressoras).
  Novo cria o caixa; no caixa salvo, o botão **Vincular este computador** liga o computador de quem clicou e guarda
  os dados dele (nome, IP, identificador) no próprio caixa. É o único caminho de vínculo.
* ``/pdv/terminais``: os computadores já vinculados, e o que sobra de gestão (bloquear, renomear, arquivar os que só
  visitaram o PDV e passar um caixa aberto para outro computador). Não é mais por onde se vincula.
* ``/pdv/terminal/*``: ações do próprio computador e a lista de impressoras do caixa dele (JSON).
* ``/pdv/impressao/{tipo}/{id}``: texto pronto de uma impressão do PDV e a impressora do caixa para ela (JSON);
  ``…/pagina`` é a mesma impressão em HTML, para o navegador quando não há impressora ou programa local.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..addons.mooduo_pos_base import impressao as IMP

from ..addons.mooduo_pos_base import terminal as T
from ..addons.mooduo_pos_base.models import PROTOCOLOS_BALANCA  # noqa: F401  (registra o PDV base)
from ..orm import Filter
from . import pdv_terminal as PT
from .records import CONFIG, _fin, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()



def _botoes_caixa(rec) -> list[dict]:
    """Botões do caixa salvo: vincular (ou buscar de novo) os dados do computador de quem está na tela."""
    base = f"/pdv/caixas/{rec.id}"
    if not rec.terminal_id:
        return [{"label": "Vincular este computador", "url": f"{base}/vincular-computador", "method": "post",
                 "primary": True, "confirm": f"O PDV deste computador passa a abrir só o {rec.nome}, e o {rec.nome} "
                 "não abre em outro computador. Use este botão no computador que será o caixa.",
                 "confirm_title": "Vincular este computador ao caixa?"}]
    return [{"label": "Buscar dados deste computador", "url": f"{base}/vincular-computador", "method": "post",
             "confirm": "Atualiza o nome, o IP e o identificador guardados no caixa com os deste computador. "
             "Se este não for o computador vinculado, o caixa passa para ele (só com o caixa fechado).",
             "confirm_title": "Buscar os dados deste computador?"},
            {"label": "Desvincular computador", "url": f"{base}/desvincular-computador", "method": "post",
             "confirm": f"O {rec.nome} fica sem computador. Quem opera o PDV por ele deixa de abrir este caixa.",
             "confirm_title": "Desvincular o computador do caixa?"}]


CONFIG["fin.caixa"] = _fin(
    "/pdv/caixas", "Caixas", "caixa", "caixas", "Novo caixa", app="pdv", active_field="ativo", admin_only=True,
    flow_buttons=_botoes_caixa,
    empty_text="Cada caixa tem número, série própria da NFC-e e o computador que o opera.")


def _numerar_caixas(request: Request) -> None:
    """Caixas antigos (sem número) ganham número e série ao abrir o cadastro."""
    env_of, _erro, _load, _render, _toast = _web()
    ctx = _load(request)
    if ctx.get("company_id"):
        with env_of(ctx) as env:
            T.garantir_numeracao(env)


def _rotas(model: str, base: str) -> None:
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        if model == "fin.caixa":
            _numerar_caixas(request)
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


_rotas("fin.caixa", "/pdv/caixas")


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _uuid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError):
        raise ValueError("Registro inválido.") from None


def _acao(request: Request, fn, sucesso: str, volta: str = "/pdv/terminais"):
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        if not ctx.get("company_id"):
            raise ValueError("Escolha a loja no topo.")
        with env_of(ctx) as env:
            fn(env, ctx)
        toast(request, "success", sucesso)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
    return RedirectResponse(volta, status_code=303)


@router.post("/pdv/caixas/{caixa_id}/vincular-computador")
def vincular_computador(request: Request, caixa_id: str):
    """Botão Vincular este computador: cadastra o computador de quem clicou, liga ao caixa e guarda os dados nele."""
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    volta = f"/pdv/caixas/{caixa_id}"
    try:
        if not ctx.get("company_id"):
            raise ValueError("Escolha a loja no topo.")
        with env_of(ctx) as env:
            caixa, _terminal, token, trocou = T.vincular_este_computador(
                env, _uuid(caixa_id), PT.token_do_pedido(request), request.headers.get("user-agent", ""),
                PT.ip_do_pedido(request))
            texto = (f"Este computador agora opera o {caixa.nome}." if trocou
                     else f"Dados deste computador atualizados no {caixa.nome}.")
            texto += f" Nome {caixa.nome_computador}, IP {caixa.ip_local}."
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", texto)
    resposta = RedirectResponse(volta, status_code=303)
    PT.garantir_cookie(request, resposta, token)
    return resposta


@router.post("/pdv/caixas/{caixa_id}/desvincular-computador")
def desvincular_computador(request: Request, caixa_id: str):
    return _acao(request, lambda env, ctx: T.desvincular(env, _uuid(caixa_id)),
                 "Computador desvinculado do caixa.", f"/pdv/caixas/{caixa_id}")


@router.post("/pdv/terminais/arquivar-pendentes")
def arquivar_pendentes(request: Request):
    """Tira da lista os computadores que só visitaram o PDV. Nada é apagado."""
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        if not ctx.get("company_id"):
            raise ValueError("Escolha a loja no topo.")
        with env_of(ctx) as env:
            quantos = T.arquivar_pendentes(env)
        toast(request, "success", (f"{quantos} computador(es) saíram da lista. O cadastro continua salvo." if quantos
                                   else "Nenhum computador pendente para arquivar."))
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
    return RedirectResponse("/pdv/terminais", status_code=303)


@router.get("/pdv/terminais", response_class=HTMLResponse)
def terminais(request: Request):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        if not ctx["user"]["is_admin"]:
            toast(request, "error", "Só administradores veem os computadores do PDV.")
            return RedirectResponse("/pdv", status_code=303)
        return render(request, "pdv_terminais.html", ctx, linhas=[], caixas=[], sem_empresa=True, meu="")
    with env_of(ctx) as env:
        admin = bool(ctx["user"]["is_admin"])
        gerente = T.pode_gerenciar_caixas(env)
        if not admin and not gerente:
            toast(request, "error", "Só administradores e gerentes do PDV veem os computadores do PDV.")
            return RedirectResponse("/pdv", status_code=303)
        caixas = [{"id": str(c.id), "nome": f"{c.codigo} {c.nome}", "terminal_id": str(c.terminal_id or ""),
                   "serie": c.serie_nfce, "aberto": bool(T._sessao_aberta(env, c.id))}
                  for c in env["fin.caixa"].search(Filter.eq("ativo", True), order="codigo, nome", limit=200)]
        por_terminal = {c["terminal_id"]: c for c in caixas if c["terminal_id"]}
        meu = T.achar_terminal(env, PT.token_do_pedido(request))
        linhas = []
        todos_t = env["pos.terminal"].search(Filter.eq("company_id", ctx["company_id"]), order="nome", limit=1000)
        arquivados = sum(1 for t in todos_t if t.ativo is False)
        pendentes = sum(1 for t in todos_t if t.ativo is not False and t.estado == "pendente"
                        and str(t.id) not in por_terminal)
        for t in (t for t in todos_t if t.ativo is not False):
            linhas.append({"id": str(t.id), "nome": t.nome, "estado": t.estado, "navegador": t.navegador or "",
                           "ip": t.ultimo_ip or "", "acesso": t.ultimo_acesso, "caixa": por_terminal.get(str(t.id)),
                           "este": bool(meu and meu.id == t.id)})
        ligado = T.controle_ligado(env)
        ativo = T.controle_ativo(env)
        orfaos = []
        if gerente:
            for o in T.caixas_abertos_em_outro_computador(env, meu):
                o["destinos"] = T.destinos_para_transferir(env, o["id"])
                orfaos.append(o)
    return render(request, "pdv_terminais.html", ctx, linhas=linhas if admin else [], caixas=caixas,
                  sem_empresa=False, controle_ligado=ligado, controle_ativo=ativo, admin=admin, gerente=gerente,
                  orfaos=orfaos, meu_id=str(meu.id) if meu else "", arquivados=arquivados, pendentes=pendentes)


@router.post("/pdv/terminais/{terminal_id}/vincular")
def vincular(request: Request, terminal_id: str, caixa_id: str = Form(...)):
    return _acao(request, lambda env, ctx: T.vincular(env, _uuid(terminal_id), _uuid(caixa_id)),
                 "Computador vinculado ao caixa.")


@router.post("/pdv/terminais/{terminal_id}/bloquear")
def bloquear(request: Request, terminal_id: str):
    return _acao(request, lambda env, ctx: T.bloquear(env, _uuid(terminal_id)), "Computador bloqueado.")


@router.post("/pdv/terminais/{terminal_id}/liberar")
def liberar(request: Request, terminal_id: str):
    return _acao(request, lambda env, ctx: T.liberar(env, _uuid(terminal_id)), "Computador liberado.")


@router.post("/pdv/terminais/{terminal_id}/renomear")
def renomear(request: Request, terminal_id: str, nome: str = Form(...)):
    return _acao(request, lambda env, ctx: T.renomear(env, _uuid(terminal_id), nome), "Nome salvo.")


@router.post("/pdv/caixas/{caixa_id}/desvincular")
def desvincular(request: Request, caixa_id: str, volta: str = Form("/pdv/terminais")):
    destino = volta if volta.startswith("/pdv") else "/pdv/terminais"
    return _acao(request, lambda env, ctx: T.desvincular(env, _uuid(caixa_id)),
                 "Computador desvinculado do caixa.", destino)


@router.post("/pdv/caixas/{caixa_id}/transferir-aberto")
def transferir_aberto(request: Request, caixa_id: str, terminal_id: str = Form(""), justificativa: str = Form("")):
    """Caixa aberto num computador perdido: o gerente passa o turno para outro computador (fica no histórico)."""
    novo_token = [None]

    def fn(env, ctx):
        destino = terminal_id
        if destino == "este":
            _exigir_gerente_aqui(env)
            meu, token = T.registrar_computador(env, PT.token_do_pedido(request), request.headers.get("user-agent", ""),
                                                PT.ip_do_pedido(request), "Computador novo do caixa")
            destino = meu.id
        T.transferir_caixa_aberto(env, _uuid(caixa_id), _uuid(destino), justificativa, ctx["user"]["id"])
        if terminal_id == "este":
            novo_token[0] = token
    resposta = _acao(request, fn, "Caixa aberto passado para o outro computador. A troca ficou no histórico do caixa.")
    PT.garantir_cookie(request, resposta, novo_token[0])
    return resposta


def _exigir_gerente_aqui(env) -> None:
    from ..orm import AccessError

    if not T.pode_gerenciar_caixas(env):
        raise AccessError("Só o administrador ou o gerente do PDV pode passar um caixa aberto para este computador.")


@router.post("/pdv/terminal/vincular-este")
def vincular_este(request: Request, caixa_id: str = Form(...)):
    """Do próprio computador (tela do PDV): o administrador liga este computador a um caixa livre."""
    novo_token = [None]

    def fn(env, ctx):
        _caixa, _terminal, token, _trocou = T.vincular_este_computador(
            env, _uuid(caixa_id), PT.token_do_pedido(request), request.headers.get("user-agent", ""),
            PT.ip_do_pedido(request))
        novo_token[0] = token
    resposta = _acao(request, fn, "Este computador agora opera o caixa escolhido.", "/pdv")
    PT.garantir_cookie(request, resposta, novo_token[0])
    return resposta


@router.get("/pdv/terminal/impressoras")
def impressoras(request: Request):
    """Impressora, papel e cópias de cada tipo de impressão do caixa deste computador (para o PDV imprimir)."""
    env_of, _erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return JSONResponse({"erro": "Escolha a loja no topo."}, status_code=422)
    with env_of(ctx) as env:
        terminal = T.achar_terminal(env, PT.token_do_pedido(request))
        caixa = T.caixa_do_terminal(env, terminal)
        if caixa is None:
            return JSONResponse({"caixa": None, "impressoras": {}})
        return JSONResponse({"caixa": {"id": str(caixa.id), "nome": caixa.nome, "serie_nfce": caixa.serie_nfce},
                             "impressoras": T.impressoras_do_caixa(env, caixa.id)})


def _impressao(request: Request, tipo: str, registro_id: str, fn):
    env_of, erro, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return JSONResponse({"erro": "Escolha a loja no topo."}, status_code=422)
    try:
        with env_of(ctx) as env:
            return fn(env, tipo, _uuid(registro_id))
    except (IMP.ImpressaoErro, ValueError) as exc:
        return JSONResponse({"erro": str(exc)}, status_code=404)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"erro": erro(exc)}, status_code=500)


@router.get("/pdv/impressao/{tipo}/{registro_id}")
def impressao(request: Request, tipo: str, registro_id: str):
    """Texto da impressão (cupom, NFC-e, sangria, fechamento…) e a impressora do caixa para o tipo."""
    return _impressao(request, tipo, registro_id, lambda env, t, i: JSONResponse(IMP.montar(env, t, i)))


@router.get("/pdv/impressao/{tipo}/{registro_id}/pagina", response_class=HTMLResponse)
def impressao_pagina(request: Request, tipo: str, registro_id: str):
    """A mesma impressão em HTML, para imprimir pelo navegador."""
    return _impressao(request, tipo, registro_id, lambda env, t, i: HTMLResponse(IMP.pagina_html(env, t, i)))
