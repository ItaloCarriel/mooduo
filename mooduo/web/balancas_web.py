"""Configurações › Operação › Balanças: teste de conexão, agendamento de envio, modelos de etiqueta e log."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_settings.balanca_models import (
    AVISO_PROTOCOLO,
    CONTEUDOS_ENVIO,
    MODELOS_ETIQUETA,
    RECORRENCIAS,
)
from ..addons.mooduo_settings.balancas import servico
from ..orm import Filter
from .records import CONFIG, form_open, list_page

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def botoes_balanca(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [
        {"url": f"/configuracoes/balancas/{rec.id}/testar", "label": "Testar conexão", "method": "post", "primary": True},
        {"url": f"/configuracoes/balancas/{rec.id}/agendar", "label": "Agendar envio", "method": "get"},
        {"url": f"/configuracoes/balancas/{rec.id}/etiquetas", "label": "Visualizar modelo de etiquetas", "method": "get"},
        {"url": "/configuracoes/balancas/log", "label": "Log de testes", "method": "get"},
    ]


CONFIG["settings.balanca"]["flow_buttons"] = botoes_balanca


def _admin(ctx) -> bool:
    return bool(ctx["user"]["is_admin"])


def _balanca(env, rid: uuid.UUID):
    balanca = env["settings.balanca"].browse([rid])
    return balanca if balanca else None


def _rotulo(opcoes, chave: str) -> str:
    for k, lbl in opcoes:
        if k == chave:
            return lbl
    return chave or "—"


@router.post("/configuracoes/balancas/{rid:uuid}/testar")
def testar_conexao(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    volta = f"/configuracoes/balancas/{rid}"
    if not _admin(ctx):
        toast(request, "error", "Só administradores testam balanças. Peça a um deles.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            balanca = _balanca(env, rid)
            if not balanca:
                toast(request, "error", "Essa balança não está disponível nesta empresa.")
                return RedirectResponse("/configuracoes/balancas", status_code=303)
            r = servico.testar_conexao(env, balanca)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success" if r.ok else "error", r.mensagem)
    return RedirectResponse(volta, status_code=303)


def _lista_agendamentos(env, balanca) -> list[dict]:
    regs = env["settings.balanca_agendamento"].search(
        Filter.eq("balanca_id", balanca.id), order="enviar_em", limit=200)
    itens = []
    for a in regs:
        itens.append({
            "id": a.id,
            "enviar_em": a.enviar_em,
            "recorrencia": _rotulo(RECORRENCIAS, a.recorrencia),
            "conteudo": _rotulo(CONTEUDOS_ENVIO, a.conteudo),
            "situacao": _rotulo([("agendado", "Agendado"), ("cancelado", "Cancelado")], a.situacao),
            "situacao_chave": a.situacao,
            "observacao": a.observacao or "",
        })
    return itens


@router.get("/configuracoes/balancas/{rid:uuid}/agendar", response_class=HTMLResponse)
def agendar_tela(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    if not _admin(ctx):
        toast(request, "error", "Só administradores agendam envio de balança. Peça a um deles.")
        return RedirectResponse(f"/configuracoes/balancas/{rid}", status_code=303)
    with env_of(ctx) as env:
        balanca = _balanca(env, rid)
        if not balanca:
            toast(request, "error", "Essa balança não está disponível nesta empresa.")
            return RedirectResponse("/configuracoes/balancas", status_code=303)
        itens = _lista_agendamentos(env, balanca)
        nome = balanca.nome
        bid = balanca.id
    return render(request, "balanca_agendamentos.html", ctx,
                  balanca={"id": bid, "nome": nome},
                  agendamentos=itens,
                  recorrencias=RECORRENCIAS,
                  conteudos=CONTEUDOS_ENVIO,
                  aviso=AVISO_PROTOCOLO,
                  erro="")


@router.post("/configuracoes/balancas/{rid:uuid}/agendar")
async def agendar_salvar(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    volta = f"/configuracoes/balancas/{rid}/agendar"
    if not _admin(ctx):
        toast(request, "error", "Só administradores agendam envio de balança. Peça a um deles.")
        return RedirectResponse(f"/configuracoes/balancas/{rid}", status_code=303)
    form = await request.form()
    bruto = str(form.get("enviar_em") or "").strip()
    try:
        with env_of(ctx) as env:
            balanca = _balanca(env, rid)
            if not balanca:
                toast(request, "error", "Essa balança não está disponível nesta empresa.")
                return RedirectResponse("/configuracoes/balancas", status_code=303)
            if not bruto:
                raise ValueError("Enviar em: informe a data e a hora do envio.")
            try:
                enviar_em = datetime.fromisoformat(bruto)
            except ValueError:
                raise ValueError("Enviar em: use data e hora válidas.") from None
            if enviar_em.tzinfo is None:
                from mooduo import clock
                enviar_em = enviar_em.replace(tzinfo=clock.fuso(env))
            servico.agendar_envio(
                env, balanca, enviar_em,
                recorrencia=str(form.get("recorrencia") or "unica"),
                conteudo=str(form.get("conteudo") or "carga_produtos"),
                observacao=str(form.get("observacao") or ""),
            )
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Envio agendado. " + AVISO_PROTOCOLO)
    return RedirectResponse(volta, status_code=303)


@router.post("/configuracoes/balancas/{rid:uuid}/agendamentos/{aid:uuid}/cancelar")
def agendar_cancelar(request: Request, rid: uuid.UUID, aid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    volta = f"/configuracoes/balancas/{rid}/agendar"
    if not _admin(ctx):
        toast(request, "error", "Só administradores cancelam envio agendado. Peça a um deles.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            ag = env["settings.balanca_agendamento"].browse([aid])
            if not ag or str(ag.balanca_id) != str(rid):
                toast(request, "error", "Esse agendamento não está disponível nesta balança.")
                return RedirectResponse(volta, status_code=303)
            servico.cancelar_agendamento(env, ag)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Agendamento cancelado. O registro continua guardado.")
    return RedirectResponse(volta, status_code=303)


@router.get("/configuracoes/balancas/{rid:uuid}/etiquetas", response_class=HTMLResponse)
def etiquetas_tela(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    if not _admin(ctx):
        toast(request, "error", "Só administradores veem os modelos de etiqueta. Peça a um deles.")
        return RedirectResponse(f"/configuracoes/balancas/{rid}", status_code=303)
    with env_of(ctx) as env:
        balanca = _balanca(env, rid)
        if not balanca:
            toast(request, "error", "Essa balança não está disponível nesta empresa.")
            return RedirectResponse("/configuracoes/balancas", status_code=303)
        dados = {"id": balanca.id, "nome": balanca.nome}
        selecionado = balanca.modelo_etiqueta or ""
    return render(request, "balanca_etiquetas.html", ctx,
                  balanca=dados, modelos=MODELOS_ETIQUETA, selecionado=selecionado)


@router.post("/configuracoes/balancas/{rid:uuid}/etiquetas")
async def etiquetas_salvar(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    volta = f"/configuracoes/balancas/{rid}/etiquetas"
    if not _admin(ctx):
        toast(request, "error", "Só administradores escolhem o modelo de etiqueta. Peça a um deles.")
        return RedirectResponse(volta, status_code=303)
    form = await request.form()
    escolha = str(form.get("modelo_etiqueta") or "").strip()
    try:
        with env_of(ctx) as env:
            balanca = _balanca(env, rid)
            if not balanca:
                toast(request, "error", "Essa balança não está disponível nesta empresa.")
                return RedirectResponse("/configuracoes/balancas", status_code=303)
            balanca.write({"modelo_etiqueta": escolha or None})
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Modelo de etiqueta salvo.")
    return RedirectResponse(volta, status_code=303)


# O log é só leitura: a lista e a ficha existem; não há rota de criar, editar nem arquivar.
@router.get("/configuracoes/balancas/log", response_class=HTMLResponse)
def log_lista(request: Request, q: str = "", offset: int = 0):
    return list_page(request, "settings.balanca_log", q, [], "", None, offset)


@router.get("/configuracoes/balancas/log/{rid:uuid}", response_class=HTMLResponse)
def log_ficha(request: Request, rid: uuid.UUID):
    return form_open(request, "settings.balanca_log", rid)
