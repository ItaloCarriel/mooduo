"""Rotas do webhook da WhatsApp Cloud API: ``GET`` e ``POST /webhooks/whatsapp``.

Ligadas ao roteador de mensagens do Serviços (``mooduo/web/mensagens_web.py``), que o ``app.py`` já carrega: assim o
``app.py`` não precisa mudar. Só respondem quando o módulo ``mooduo_whatsapp`` está instalado e a instalação é a central
(``MOODUO_WA_CENTRAL=1``); fora disso, 404.
"""

from __future__ import annotations

import json
import logging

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


def _admin_config(request: Request, *, testar: bool):
    from fastapi import HTTPException

    from mooduo.web.app import env_of, load_context, render

    from . import conexao_meta as CM

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403, "Somente administradores.")
    with env_of(ctx) as env:
        if not WH.instalado(env.conn):
            raise HTTPException(404, "Módulo não instalado.")
        dados = CM.config(env)
        resultado = CM.diagnosticar(env) if testar else None
    resp = render(request, "whatsapp_conexao.html", ctx, wa=dados, resultado=resultado)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@router.get("/configuracoes/whatsapp/conexao")
def whatsapp_conexao(request: Request):
    return _admin_config(request, testar=False)


@router.post("/configuracoes/whatsapp/conexao")
def whatsapp_conexao_testar(request: Request):
    return _admin_config(request, testar=True)
