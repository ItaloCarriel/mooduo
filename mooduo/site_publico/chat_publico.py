"""Rotas públicas do chat. Sessões de visitante não são contas do ERP."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import chat_store as DB

COOKIE = "mooduo_site_chat"
ESTATICOS = Path(__file__).with_name("estatico")
SEM_CACHE = {"Cache-Control": "no-store"}
WIDGET = """<div class="sc">
<section class="sc-panel" id="sc-panel" aria-labelledby="sc-title" hidden>
<header class="sc-head"><div><strong id="sc-title">Atendimento Mooduo</strong>
<small>Chat do site</small></div>
<button class="sc-close" type="button" aria-label="Fechar chat">&times;</button></header>
<div class="sc-log" role="log" aria-live="polite"><p class="sc-bubble">Olá! Como podemos ajudar?</p></div>
<form class="sc-compose"><input aria-label="Sua mensagem" maxlength="1000"
placeholder="Digite sua mensagem…" required>
<button class="sc-send" type="submit">Enviar</button></form>
<p class="sc-note" role="status" data-chat-aviso></p>
<p class="sc-note">Não envie senhas ou dados de cartão. <a href="/privacidade">Política de privacidade</a>.</p>
</section>
<button type="button" class="sc-launch" aria-controls="sc-panel" aria-expanded="false">
<span aria-hidden="true">💬</span> Conversar agora</button>
</div>"""
LIMITE_BYTES = 8192


def origem():
    cfg = DB.config()
    valor = os.getenv("MOODUO_SITE_URL_PUBLICA", "").rstrip("/")
    try:
        url = urlsplit(valor)
        if cfg and url.hostname and not (url.username or url.password or url.path or url.query or url.fragment):
            if url.scheme == "https" or (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost"}):
                return valor
    except ValueError:
        pass
    return None


def resposta(dados, status=200):
    return JSONResponse(dados, status_code=status, headers=SEM_CACHE)


def cookie(request):
    valor = request.cookies.get(COOKIE, "")
    return valor if DB.TOKEN.fullmatch(valor) else None


def registrar(app, pasta_atual):
    @app.get("/atendimento/interface.css")
    @app.get("/atendimento/interface.js")
    def asset(request: Request):
        nome = request.url.path.rsplit("/", 1)[-1]
        tipo = "text/css" if nome.endswith(".css") else "text/javascript"
        return FileResponse(ESTATICOS / f"chat-{nome}", media_type=tipo)

    @app.get("/atendimento/conversa")
    def conversa(request: Request):
        base = origem()
        if not base or not pasta_atual():
            return resposta({"erro": "Chat indisponível."}, 404)
        sessao = cookie(request)
        try:
            itens = DB.conversa_visitante(DB.config(), sessao) if sessao else []
        except (sqlite3.Error, OSError):
            return resposta({"erro": "Chat indisponível no momento."}, 503)
        r = resposta({"itens": itens})
        if not sessao:
            r.set_cookie(COOKIE, secrets.token_urlsafe(32), max_age=DB.REABRIR, path="/atendimento/",
                         httponly=True, secure=base.startswith("https:"), samesite="strict")
        return r

    @app.post("/atendimento/conversa")
    async def enviar(request: Request):
        base = origem()
        if not base or not pasta_atual():
            return resposta({"erro": "Chat indisponível."}, 404)
        if request.headers.get("origin") != base or not cookie(request):
            return resposta({"erro": "Reabra o chat para enviar."}, 403)
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return resposta({"erro": "Formato inválido."}, 415)
        conteudo = bytearray()
        async for pedaco in request.stream():
            if len(conteudo) + len(pedaco) > LIMITE_BYTES:
                return resposta({"erro": "Mensagem muito longa."}, 413)
            conteudo.extend(pedaco)
        try:
            dados = json.loads(conteudo)
            corpo = dados["mensagem"].strip()
            corpo.encode("utf-8")
            chave = str(uuid.UUID(dados["chave"]))
            if not 1 <= len(corpo) <= 1000 or "\x00" in corpo:
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            return resposta({"erro": "Informe uma mensagem de até 1.000 caracteres."}, 422)
        try:
            itens = await run_in_threadpool(DB.conversar, DB.config(), cookie(request), corpo, chave)
        except DB.Limite:
            return resposta({"erro": "Aguarde um minuto e tente novamente."}, 429)
        except (sqlite3.Error, OSError):
            return resposta({"erro": "Não foi possível enviar. Tente novamente."}, 503)
        r = resposta({"itens": itens})
        r.set_cookie(COOKIE, cookie(request), max_age=DB.REABRIR, path="/atendimento/",
                     httponly=True, secure=base.startswith("https:"), samesite="strict")
        return r


def pagina_com_chat(arquivo, status):
    if not origem() or status != 200 or not (arquivo.parent / "privacidade.html").is_file():
        return None
    html = arquivo.read_text(encoding="utf-8")
    if "</body>" not in html or "</head>" not in html:
        return None
    html = html.replace("</head>", '<link rel="stylesheet" href="/atendimento/interface.css"></head>', 1)
    html = html.replace("</body>", WIDGET + '<script defer src="/atendimento/interface.js"></script></body>', 1)
    return Response(html, media_type="text/html", headers={"Cache-Control": "public, max-age=300"})
