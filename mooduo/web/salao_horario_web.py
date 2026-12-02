"""Lembrete e confirmação do horário do salão: a página pública em que a cliente confirma ou cancela, os botões que
deixam a mensagem na fila e a fila de mensagens do agendamento. Nada é enviado por aqui."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import agenda as AG
from ..addons.mooduo_service import lembrete as LB
from ..addons.mooduo_service import mensagens as MS
from ..addons.mooduo_service.servico import OsErro
from .aprovacao_web import _abrir

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


# ------------------------------------------------------------------ página pública (sem login)
def _publico(env, token: str):
    ag = LB.do_token(env, token)
    if ag is None:
        return None
    dados = LB._dados(env, ag)
    ini = AG._sem_tz(ag.inicio)
    return {"ag": ag, "empresa": dados["empresa"], "servico": dados["servico"], "profissional": dados["profissional"],
            "quando": f"{dados['dia']} às {dados['hora']}", "passou": ini.date() < AG.hoje(env)}


@router.get("/aprovar/horario/{cid}/{token}", response_class=HTMLResponse)
def horario_pagina(request: Request, cid: uuid.UUID, token: str):
    from .app import render

    with _abrir(cid) as env:
        dados = _publico(env, token)
        if dados is None:
            return HTMLResponse("<h1>Link não encontrado</h1><p>Fale com a empresa para receber um novo.</p>",
                                status_code=404)
        return render(request, "agendamento_publico.html", None, **dados, cid=cid, token=token)


@router.post("/aprovar/horario/{cid}/{token}")
def horario_responder(request: Request, cid: uuid.UUID, token: str, acao: str = Form(...)):
    from .app import toast

    if acao not in ("confirmar", "cancelar"):                      # qualquer outro valor cancelava o horário da cliente
        toast(request, "error", "Escolha Confirmar ou Cancelar horário.")
        return RedirectResponse(f"/aprovar/horario/{cid}/{token}", status_code=303)
    try:
        with _abrir(cid) as env:
            LB.responder_horario(env, token, acao == "confirmar")
        toast(request, "success", "Horário confirmado. Até lá!" if acao == "confirmar"
              else "Horário cancelado. Quando quiser, é só marcar outro.")
    except OsErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/aprovar/horario/{cid}/{token}", status_code=303)


# ------------------------------------------------------------------ atendente: botões e fila
def _so_balcao(env):
    from .servico_web import papel_do_env

    if papel_do_env(env)[0] == "tecnico":
        raise OsErro("Mensagens ao cliente são do atendente ou do gerente.")


@router.post("/servicos/agendamentos/{rid}/mensagem/{modelo}")
def mensagem_do_horario(request: Request, rid: uuid.UUID, modelo: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            ag = env["svc.agendamento"].browse([rid])
            if not ag:
                raise OsErro("Agendamento não encontrado nesta empresa.")
            LB.preparar_mensagem(env, ag, modelo)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, OsErro) else friendly_error(exc))
        return RedirectResponse(f"/servicos/agendamentos/{rid}", status_code=303)
    toast(request, "success", "Mensagem pronta na fila. Confira e envie.")
    return RedirectResponse(f"/servicos/agendamentos/{rid}/mensagens", status_code=303)


@router.get("/servicos/agendamentos/{rid}/mensagens", response_class=HTMLResponse)
def mensagens_do_horario_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    base = str(request.base_url)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            ag = env["svc.agendamento"].browse([rid])
            if not ag:
                raise OsErro("Agendamento não encontrado nesta empresa.")
            from ..addons.mooduo_service.envio import canais_ligados

            ligados = canais_ligados(env)
            from ..addons.mooduo_service.envio import base_publica

            base = base_publica(env, base)      # o link da cliente nunca sai com localhost quando há endereço público
            itens = [{"id": n.id, "canal": n.canal, "destino": n.destino or "", "assunto": n.assunto or "",
                      "texto": MS.texto_final(n, base), "estado": n.estado, "quando": n.criada_em,
                      "enviada": n.enviada_em, "url": MS.url_de_envio(n, base), "erro": n.erro,
                      "automatico": n.canal in ligados} for n in LB.mensagens_do_agendamento(env, rid)]
            dados = LB._dados(env, ag)
            info = {"id": ag.id, "titulo": f"{dados['servico']} · {dados['dia']} às {dados['hora']}",
                    "cliente": dados["cliente"], "confirmacao": ag.confirmacao or "", "estado": ag.estado}
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
        return RedirectResponse("/servicos/agenda", status_code=303)
    return render(request, "agendamento_mensagens.html", ctx, ag=info, mensagens=itens, modelos=LB.MODELOS)
