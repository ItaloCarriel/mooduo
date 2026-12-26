"""Backend público opt-in de contato e chamados; nenhum layout novo.

A interface deverá obter sessão por ação e anexar o CSRF antes de enviar.
Nenhuma credencial Cloud chega ao navegador; sem fallback para fila legada.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import cloud_conteudo as cloud
from .trial import _form, _limite, _um

router = APIRouter()
_ORIGIN = "https://mooduo.com.br"
_HASH = re.compile(r"[0-9a-f]{64}")
_COOKIE = {"leads": "__Host-mooduo-lead", "tickets": "__Host-mooduo-ticket"}
_TTL = 1800


def ativo():
    return os.environ.get("MOODUO_SITE_CLOUD_INTAKE_ENABLED") == "1"


def _erro(status, texto, retry_after=None):
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse({"erro": texto}, status_code=status, headers=headers)


def _aceite():
    from mooduo.site_publico.app import pasta_atual
    pasta = pasta_atual()
    try:
        v = json.loads((pasta / "aceite.json").read_bytes())["trial_consent"]["privacy"]
        if not (pasta / "privacidade.html").is_file() or not _HASH.fullmatch(v):
            raise ValueError
        return v
    except (TypeError, AttributeError, OSError, KeyError, ValueError):
        raise cloud.CloudSiteErro(503) from None


def _assinatura(token, tipo, chave, quando, revision):
    mensagem = f"mooduo-intake-v1:{tipo}:{chave}:{quando}:{revision}"
    return hmac.new(token.encode("ascii"), mensagem.encode(), hashlib.sha256).hexdigest()


def _contexto(tipo):
    if tipo not in _COOKIE:
        raise cloud.CloudSiteErro(404)
    if not ativo():
        raise cloud.CloudSiteErro(503)
    return cloud._token("INGEST"), _aceite()


@router.get("/contato/cloud/sessao/{tipo}", include_in_schema=False)
def obter_sessao(tipo: str, request: Request):
    try:
        token, revision = _contexto(tipo)
    except cloud.CloudSiteErro as exc:
        return _erro(exc.status, "Canal de atendimento indisponível.")
    if not _limite(request, "site-intake-session-" + tipo, 20):
        return _erro(429, "Aguarde e tente novamente.", 600)
    chave, quando = str(uuid4()), str(int(time.time()))
    csrf = quando + "." + _assinatura(token, tipo, chave, quando, revision)
    r = JSONResponse({"csrf": csrf, "consent_revision": revision}, headers={"Cache-Control": "no-store"})
    r.set_cookie(_COOKIE[tipo], chave, max_age=_TTL, secure=True, httponly=True,
                 samesite="strict", path="/")
    return r


def _validar(tipo, request, form, token, revision):
    comuns = {"csrf", "consent_revision", "aceite", "nome", "email", "empresa", "mensagem"}
    nomes = comuns | ({"telefone"} if tipo == "leads" else {"assunto"})
    if set(form) != nomes or request.headers.getlist("origin") != [_ORIGIN]:
        raise ValueError
    chave = request.cookies.get(_COOKIE[tipo], "")
    if str(UUID(chave)) != chave or UUID(chave).version != 4:
        raise ValueError
    quando, assinado = _um(form, "csrf", 85).split(".", 1)
    idade = time.time() - int(quando)
    if not 0 <= idade <= _TTL or not _HASH.fullmatch(assinado):
        raise ValueError
    if not hmac.compare_digest(assinado, _assinatura(token, tipo, chave, quando, revision)):
        raise ValueError
    if _um(form, "aceite", 1) != "1" or _um(form, "consent_revision", 64) != revision:
        raise ValueError
    envio = {"idempotency_key": chave, "consent_revision": revision}
    for c, limite in {"nome": 180, "email": 254, "empresa": 180}.items():
        envio[c] = _um(form, c, limite, obrigatorio=c != "empresa")
    # Mensagem permite quebras de linha, mas bloqueia caracteres de controle.
    linhas = form["mensagem"]
    if len(linhas) != 1:
        raise ValueError
    msg = linhas[0].strip()
    if not msg or len(msg) > 3000 or any(ord(c) < 32 and c not in "\n\r\t" or ord(c) == 127 for c in msg):
        raise ValueError
    envio["mensagem"] = msg
    c = "telefone" if tipo == "leads" else "assunto"
    envio[c] = _um(form, c, 30 if tipo == "leads" else 180, obrigatorio=tipo != "leads")
    return envio


@router.post("/contato/cloud/{tipo}", include_in_schema=False)
async def enviar(tipo: str, request: Request):
    try:
        token, revision = _contexto(tipo)
    except cloud.CloudSiteErro as exc:
        return _erro(exc.status, "Canal de atendimento indisponível.")
    if request.headers.get("origin") != _ORIGIN:
        return _erro(403, "Origem inválida.")
    if not _limite(request, "site-intake-post-" + tipo, 5):
        return _erro(429, "Aguarde e tente novamente.", 600)
    try:
        form = await _form(request)
        envio = _validar(tipo, request, form, token, revision)
    except (ValueError, UnicodeError, KeyError, TypeError):
        return _erro(422, "Confira os dados e a política de privacidade antes de enviar.")
    try:
        rid = await run_in_threadpool(cloud.encaminhar, tipo, envio)
    except cloud.CloudSiteErro as exc:
        if exc.status == 429:
            return _erro(429, "Aguarde e tente novamente.", exc.retry_after)
        if exc.status == 409:
            return _erro(409, "Solicitação já usada. Inicie um novo formulário.")
        if exc.status == 422:
            return _erro(422, "Confira os dados e a política de privacidade antes de enviar.")
        return _erro(503, "Não foi possível confirmar o recebimento. Tente novamente sem alterar os dados.")
    return JSONResponse({"request_id": rid}, status_code=202, headers={"Cache-Control": "no-store"})
