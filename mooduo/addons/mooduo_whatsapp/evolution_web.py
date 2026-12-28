"""Tela de conexão da Evolution API dentro do módulo de WhatsApp (``/whatsapp/evolution``).

Mostra servidor/instância/número/canal escolhido, o estado da conexão e gera o QR Code para ler
no celular da empresa. Só administradores. A configuração dos campos fica em
``/whatsapp/configuracoes`` (Configurações › WhatsApp), junto com a escolha Meta/Evolution.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import evolution_api as EA
from .cloud_api import WhatsAppErro, eh_central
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


def _chat_disponivel(env):
    from ..mooduo_mensagens.canais import chat_ligado

    return chat_ligado(env)


def _estado(dados):
    if not all(dados[k] for k in ("url", "instancia", "chave")):
        return "close"
    estado = EA.estado(dados["url"], dados["chave"], dados["instancia"])
    if estado not in ("open", "connecting", "close"):
        raise WhatsAppErro("O servidor não confirmou o estado da conexão. Atualize o status.")
    return estado


def _qr_png(raw):
    """Só imagem PNG válida, limitada, retornada pela integração; nunca SVG/HTML."""
    if not isinstance(raw, str):
        return None
    prefix = "data:image/png;base64,"
    valor = raw[len(prefix):] if raw.startswith(prefix) else raw
    if len(valor) > 1_400_000:
        return None
    try:
        conteudo = base64.b64decode(valor, validate=True)
    except (ValueError, binascii.Error):
        return None
    if not conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return prefix + valor


def _pagina(request, ctx, env, *, estado="close", qr=None, pareamento=None, erro=None):
    _env_of, _lc, render, _toast = _web()
    dados = _dados(env)
    pronta = dados["provedor"] == "evolution" and all(dados[x] for x in ("url", "instancia", "chave"))
    dados.pop("chave")
    resposta = render(request, "whatsapp_evolution.html", ctx, estado=estado, qr=qr, pronta=pronta,
                       empresa=str(env.company_id), chat_disponivel=_chat_disponivel(env),
                       central=eh_central(), pareamento=pareamento, erro=erro, **dados)
    resposta.headers["Cache-Control"] = "no-store, private"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    return resposta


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
        try:
            estado = _estado(dados)
        except WhatsAppErro as exc:
            erro = str(exc)
        return _pagina(request, ctx, env, estado=estado, erro=erro)


@router.get("/whatsapp/evolution/status")
def evolution_status(request: Request, empresa: str, instancia: str):
    """Consulta do pareamento somente na sessão administrativa e na empresa/instância originais."""
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    headers = {"Cache-Control": "no-store, private"}
    if not ctx["user"]["is_admin"]:
        return JSONResponse({"erro": "Acesso restrito a administradores."}, status_code=403, headers=headers)
    with env_of(ctx) as env:
        dados = _dados(env)
        if (str(env.company_id) != empresa or dados["instancia"] != instancia or
                dados["provedor"] != "evolution" or not all(dados[k] for k in ("url", "instancia", "chave"))):
            return JSONResponse({"erro": "A empresa ou a configuração mudou. Abra a Evolution novamente."},
                                status_code=409, headers=headers)
        try:
            estado = _estado(dados)
        except WhatsAppErro:
            return JSONResponse({"erro": "Não foi possível confirmar a conexão."}, status_code=502, headers=headers)
        return JSONResponse({"estado": estado, "chat": estado == "open" and _chat_disponivel(env)}, headers=headers)


@router.post("/whatsapp/evolution/conectar")
def evolution_conectar(request: Request):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        if dados["provedor"] != "evolution" or not all(dados[k] for k in ("url", "instancia", "chave")):
            return _pagina(request, ctx, env, erro="Selecione Evolution API e preencha o acesso em Configurações.")
        try:
            estado = _estado(dados)
            if estado == "open":
                if _chat_disponivel(env):
                    return RedirectResponse("/chat", status_code=303)
                return _pagina(request, ctx, env, estado=estado)
            r = EA.conectar(dados["url"], dados["chave"], dados["instancia"], dados["numero"])
            qr = _qr_png(r.get("base64"))
            codigo = r.get("pairingCode")
            pareamento = codigo if isinstance(codigo, str) and re.fullmatch(r"[A-Za-z0-9-]{4,32}", codigo) else None
            # A ausência de um QR não é prova de conexão: consulte o servidor.
            estado = _estado(dados)
            if estado == "open":
                if _chat_disponivel(env):
                    return RedirectResponse("/chat", status_code=303)
                return _pagina(request, ctx, env, estado=estado)
            if qr or pareamento:
                return _pagina(request, ctx, env, estado="connecting", qr=qr, pareamento=pareamento)
            return _pagina(request, ctx, env, estado=estado,
                           erro="O servidor ainda não forneceu o QR Code. Tente gerar novamente.")
        except WhatsAppErro as exc:
            return _pagina(request, ctx, env, erro=str(exc))



@router.post("/whatsapp/evolution/webhook")
def evolution_webhook_configurar(request: Request):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    if (negado := _admin(request, ctx)) is not None:
        return negado
    with env_of(ctx) as env:
        dados = _dados(env)
        if not eh_central():
            return _pagina(request, ctx, env, erro="O recebimento ainda não está habilitado nesta instalação.")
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
