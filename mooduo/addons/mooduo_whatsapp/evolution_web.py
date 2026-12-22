"""Tela de conexão da Evolution API dentro do módulo de WhatsApp (``/whatsapp/evolution``).

Mostra servidor/instância/número/canal escolhido, o estado da conexão e gera o QR Code para ler
no celular da empresa. Só administradores. A configuração dos campos fica em
``/whatsapp/configuracoes`` (Configurações › WhatsApp), junto com a escolha Meta/Evolution.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import evolution_api as EA
from .cloud_api import WhatsAppErro
from .envio_wa import _cfg, _chave_evolution, provedor

log = logging.getLogger("mooduo.whatsapp.evolution_web")
router = APIRouter()


def _web():
    from mooduo.web.app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


def _dados(env) -> dict:
    return {"url": str(_cfg(env, "wa_url") or ""), "instancia": str(_cfg(env, "wa_instancia") or ""),
            "numero": str(_cfg(env, "wa_evolution_numero") or ""), "provedor": provedor(env),
            "chave": _chave_evolution(env) or ""}


def _pagina(request, ctx, env, *, estado="close", qr=None, pareamento=None, erro=None):
    _env_of, _lc, render, _toast = _web()
    dados = _dados(env)
    dados.pop("chave")
    return render(request, "whatsapp_evolution.html", ctx, estado=estado, qr=qr,
                  pareamento=pareamento, erro=erro, **dados)


def _admin(request, ctx):
    if ctx["user"]["is_admin"]:
        return None
    _env_of, _lc, _render, toast = _web()
    toast(request, "error", "Só administradores conectam o WhatsApp da empresa.")
    return RedirectResponse("/whatsapp/configuracoes", status_code=303)


@router.get("/whatsapp/evolution", response_class=HTMLResponse)
def evolution_pagina(request: Request):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        estado, erro = "close", None
        if dados["url"] and dados["instancia"] and dados["chave"]:
            try:
                estado = EA.estado(dados["url"], dados["chave"], dados["instancia"])
            except WhatsAppErro as exc:
                erro = str(exc)
        return _pagina(request, ctx, env, estado=estado, erro=erro)


@router.post("/whatsapp/evolution/conectar")
def evolution_conectar(request: Request):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        try:
            r = EA.conectar(dados["url"], dados["chave"], dados["instancia"], dados["numero"])
        except WhatsAppErro as exc:
            return _pagina(request, ctx, env, erro=str(exc))
        qr = r.get("base64") if isinstance(r.get("base64"), str) else None
        if qr and not qr.startswith("data:"):
            qr = "data:image/png;base64," + qr
        pareamento = r.get("pairingCode") if isinstance(r.get("pairingCode"), str) else None
        estado = "open" if not qr and not pareamento else "connecting"
        return _pagina(request, ctx, env, estado=estado, qr=qr, pareamento=pareamento)


@router.post("/whatsapp/evolution/webhook")
def evolution_webhook_configurar(request: Request):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        destino = str(request.base_url).rstrip("/") + "/webhooks/whatsapp/evolution"
        try:
            EA.configurar_webhook(dados["url"], dados["chave"], dados["instancia"], destino, dados["chave"])
        except WhatsAppErro as exc:
            return _pagina(request, ctx, env, erro=str(exc))
        toast(request, "success", "Recebimento configurado: as mensagens do número chegam ao Mooduo.")
        return RedirectResponse("/whatsapp/evolution", status_code=303)


@router.post("/whatsapp/evolution/desconectar")
def evolution_desconectar(request: Request):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        try:
            EA.desconectar(dados["url"], dados["chave"], dados["instancia"])
        except WhatsAppErro as exc:
            return _pagina(request, ctx, env, erro=str(exc))
        toast(request, "success", "Dispositivo desconectado. O WhatsApp do celular continua normal.")
        return RedirectResponse("/whatsapp/evolution", status_code=303)
