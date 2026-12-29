"""Rotas do webhook da WhatsApp Cloud API: ``GET`` e ``POST /webhooks/whatsapp``.

Ligadas ao roteador de mensagens do Serviços (``mooduo/web/mensagens_web.py``), que o ``app.py`` já carrega: assim o
``app.py`` não precisa mudar. Só respondem quando o módulo ``mooduo_whatsapp`` está instalado e a instalação é a central
(``MOODUO_WA_CENTRAL=1``); fora disso, 404.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from . import webhook as WH
from .cloud_api import eh_central

log = logging.getLogger("mooduo.whatsapp.webhook")
router = APIRouter()
LIMITE_CORPO = 1024 * 1024


def _ativo() -> bool:
    from mooduo import db

    if not eh_central():
        return False
    try:
        with db.init_pool().connection() as conn:
            return WH.instalado(conn)
    except Exception:  # noqa: BLE001
        return False


@router.get("/webhooks/whatsapp")
def whatsapp_verificar(request: Request):
    if not _ativo():
        return PlainTextResponse("não encontrado", status_code=404)
    q = request.query_params
    desafio = WH.verificar_get(q.get("hub.mode"), q.get("hub.verify_token"), q.get("hub.challenge"))
    if desafio is None:
        log.warning("webhook whatsapp: verificação recusada")
        return PlainTextResponse("verificação recusada", status_code=403)
    return PlainTextResponse(desafio, status_code=200)


@router.post("/webhooks/whatsapp")
async def whatsapp_evento(request: Request):
    if not _ativo():
        return JSONResponse({"ok": False}, status_code=404)
    corpo = await request.body()
    if len(corpo) > LIMITE_CORPO:
        return JSONResponse({"ok": False}, status_code=413)
    if not WH.verificar_assinatura(corpo, request.headers.get("x-hub-signature-256")):
        log.warning("webhook whatsapp: assinatura ausente ou inválida; nada gravado")
        return JSONResponse({"ok": False}, status_code=403)
    try:
        payload = json.loads(corpo.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict):
        from mooduo import db

        with db.init_pool().connection() as conn:
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                from mooduo.uuid7 import uuid7

                WH._marcar_sistema(conn)
                conn.execute("INSERT INTO wa_evento_quarentena (id, tipo, motivo, bruto) "
                             "VALUES (%s, 'outro', 'corpo ilegível', %s::jsonb)",
                             (uuid7(), json.dumps({"ilegivel": corpo[:2000].decode("utf-8", "replace")}),))
        return JSONResponse({"ok": True})
    from starlette.concurrency import run_in_threadpool

    resumo = await run_in_threadpool(WH.processar, payload)
    return JSONResponse({"ok": True, **resumo})


@router.post("/webhooks/whatsapp/evolution")
async def evolution_evento(request: Request):
    """Eventos da Evolution API (instância de cada empresa, segredo no cabeçalho)."""
    if not _ativo():
        return JSONResponse({"ok": False}, status_code=404)
    corpo = await request.body()
    if len(corpo) > LIMITE_CORPO:
        return JSONResponse({"ok": False}, status_code=413)
    try:
        payload = json.loads(corpo.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False}, status_code=400)
    from starlette.concurrency import run_in_threadpool

    from . import evolution_webhook as EW

    resumo = await run_in_threadpool(EW.processar, payload, request.headers.get("x-mooduo-segredo"))
    if not resumo.pop("autorizado", False):
        return JSONResponse({"ok": False}, status_code=403)
    return JSONResponse({"ok": True, **resumo})


@router.post("/webhooks/whatsapp/evolution-chat/{company_id}/{account_id}")
async def evolution_chat_evento(request: Request, company_id: UUID, account_id: UUID):
    """Separate pilot endpoint. No scans, quarantine, raw request logs or Central bypass."""
    from starlette.concurrency import run_in_threadpool

    from mooduo import db

    from . import evolution_chat as C
    from . import evolution_chat_media as M

    if str(company_id) != os.getenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY"):
        return JSONResponse({"ok": False}, status_code=404)
    segredo = request.headers.get("x-mooduo-segredo", "")
    if not segredo.isascii() or not hmac.compare_digest(segredo, C._secret(company_id, account_id)):
        return JSONResponse({"ok": False}, status_code=403)
    limite = M.MAX_ENVELOPE if M.habilitado() else 65536
    tamanho = request.headers.get("content-length")
    if tamanho is not None and (not tamanho.isascii() or not tamanho.isdecimal() or len(tamanho) > 12
                                 or int(tamanho) > limite):
        return JSONResponse({"ok": False}, status_code=413)
    corpo = bytearray()
    async for bloco in request.stream():
        if len(corpo) + len(bloco) > limite:
            return JSONResponse({"ok": False}, status_code=413)
        corpo.extend(bloco)
    try:
        payload = json.loads(corpo)
    except (ValueError, UnicodeDecodeError):
        return JSONResponse({"ok": False}, status_code=400)

    def receber():
        with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
            return C.receber(env, account_id, segredo, payload)

    aceito = await run_in_threadpool(receber)
    return JSONResponse({"ok": bool(aceito)}, status_code=200 if aceito else 403,
                        headers={"Cache-Control": "no-store"})
