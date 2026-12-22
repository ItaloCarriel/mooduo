"""Mensagens ao cliente (WhatsApp e e-mail prontos para enviar) e relatórios dos serviços."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import mensagens as MS
from ..addons.mooduo_service import relatorios as RL
from ..addons.mooduo_service.servico import OsErro
from ..addons.mooduo_settings.relatorio import _brl
from ..orm import Filter

# Webhook da WhatsApp Cloud API (módulo opcional mooduo_whatsapp): entra por aqui para não mexer no app.py.
from ..addons.mooduo_whatsapp.evolution_web import router as _whatsapp_evolution_router
from ..addons.mooduo_whatsapp.webhook_web import router as _whatsapp_webhook_router

# Webhook da 99Food (módulo opcional mooduo_food99): só guarda os eventos na quarentena, 404 se o módulo não estiver instalado.
from ..addons.mooduo_food99.webhook_web import router as _food99_webhook_router

router = APIRouter()

router.include_router(_whatsapp_webhook_router)
router.include_router(_whatsapp_evolution_router)
router.include_router(_food99_webhook_router)


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _so_balcao(env):
    """Mensagens e relatórios são do atendente e do gerente."""
    from .servico_web import papel_do_env

    if papel_do_env(env)[0] == "tecnico":
        raise OsErro("Mensagens e relatórios são do atendente ou do gerente.")


def _fila_de(n) -> str:
    """Volta para a fila da OS, ou para a do agendamento quando a mensagem é do horário."""
    if n.ordem_id:
        return f"/servicos/{n.ordem_id}/mensagens"
    return f"/servicos/agendamentos/{n.agendamento_id}/mensagens"


@router.get("/servicos/{rid}/mensagens", response_class=HTMLResponse)
def mensagens_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    base = str(request.base_url)
    with env_of(ctx) as env:
        ordem = env["svc.ordem"].browse([rid])
        try:
            _so_balcao(env)
            if not ordem:
                raise OsErro("OS não encontrada nesta empresa.")
        except OsErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/servicos", status_code=303)
        from ..addons.mooduo_service.envio import canais_ligados

        ligados = canais_ligados(env)
        from ..addons.mooduo_service.envio import base_publica

        base = base_publica(env, base)          # o link da cliente nunca sai com localhost quando há endereço público
        itens = [{"id": n.id, "canal": n.canal, "destino": n.destino or "", "assunto": n.assunto or "",
                  "texto": MS.texto_final(n, base), "estado": n.estado, "quando": n.criada_em, "enviada": n.enviada_em,
                  "url": MS.url_de_envio(n, base), "erro": n.erro, "automatico": n.canal in ligados}
                 for n in env["svc.notificacao"].search(Filter.eq("ordem_id", rid), order="criada_em desc, id", limit=200)]
        info = {"id": ordem.id, "nome": ordem.nome, "cliente": ordem.cliente_nome or ""}
        from ..views import ramo_do_env
        pet = ramo_do_env(env) == "petshop"
    return render(request, "servicos_mensagens.html", ctx, os=info, mensagens=itens, pet=pet)


def _acao(request: Request, fn, ok: str, volta: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            novo_volta = fn(env)
            volta = novo_volta or volta
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, OsErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


@router.post("/servicos/mensagens/{nid}/estado/{novo}")
def mensagem_estado(request: Request, nid: uuid.UUID, novo: str):
    def mudar(env):
        n = env["svc.notificacao"].browse([nid])
        if not n:
            raise OsErro("Mensagem não encontrada.")
        MS.marcar(env, n, novo)
        return _fila_de(n)

    return _acao(request, mudar, "Mensagem atualizada.", "/servicos")


@router.post("/servicos/mensagens/{nid}/enviar")
def mensagem_enviar(request: Request, nid: uuid.UUID):
    """Envia agora, pelo canal ligado em Configurações › Serviços (o agendador faria o mesmo a seguir)."""
    from ..addons.mooduo_service import envio as EV

    base = str(request.base_url)

    def enviar(env):
        n = env["svc.notificacao"].browse([nid])
        if not n:
            raise OsErro("Mensagem não encontrada.")
        if n.estado == "enviada":
            raise OsErro("Esta mensagem já foi enviada.")
        base_url = EV.base_publica(env, base)
        if not EV.enviar_uma(env, n, base_url):
            raise OsErro(env["svc.notificacao"].browse([nid]).erro or "Não foi possível enviar.")
        return _fila_de(n)

    return _acao(request, enviar, "Mensagem enviada.", "/servicos")


@router.post("/servicos/{rid}/mensagens")
def mensagem_nova(request: Request, rid: uuid.UUID, canal: str = Form("whatsapp"), texto: str = Form(""),
                  assunto: str = Form("")):
    def criar(env):
        ordem = env["svc.ordem"].browse([rid])
        if not ordem:
            raise OsErro("OS não encontrada nesta empresa.")
        if not texto.strip():
            raise OsErro("Escreva a mensagem.")
        if canal not in ("whatsapp", "email"):
            raise OsErro("Escolha WhatsApp ou e-mail.")
        MS.criar_notificacao(env, ordem, MS.preencher(texto.strip(), MS._dados(env, ordem)),
                             assunto=assunto.strip(), canal=canal)

    return _acao(request, criar, "Mensagem pronta para enviar.", f"/servicos/{rid}/mensagens")


# ------------------------------------------------------------------ relatórios
@router.get("/servicos/relatorios", response_class=HTMLResponse)
def relatorios(request: Request):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    qp = request.query_params

    def data(v, padrao):
        try:
            return dt.date.fromisoformat(v) if v else padrao
        except ValueError:
            return padrao

    with env_of(ctx) as env:
        try:
            _so_balcao(env)
        except OsErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/servicos", status_code=303)
        from ..addons.mooduo_service.servico import _hoje

        de0, ate0 = RL.periodo_padrao(_hoje(env))
        de, ate = data(qp.get("de"), de0), data(qp.get("ate"), ate0)
        if ate < de:
            de, ate = ate, de
        try:
            tipo_id = uuid.UUID(qp.get("tipo")) if qp.get("tipo") else None
        except ValueError:
            tipo_id = None
        dados = RL.resumo(env, de, ate, tipo_id)
        from ..views import ramo_do_env
        from .renderer import dominio_do_ramo

        pet = ramo_do_env(env) == "petshop"               # no pet shop: "atendimentos" e "profissionais", só os tipos dele
        tipos = [(t.id, t.nome) for t in env["svc.tipo"].search(
            Filter.and_(Filter.TRUE, dominio_do_ramo(env, "svc.tipo")), order="nome", limit=100)]
    return render(request, "servicos_relatorios.html", ctx, d=dados, tipos=tipos, tipo_sel=str(tipo_id or ""), brl=_brl,
                  pet=pet)
