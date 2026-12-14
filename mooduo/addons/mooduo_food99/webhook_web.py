"""Webhook da 99Food: ``POST /integracoes/99food/webhook``.

Só guarda o que chega (corpo bruto e cabeçalhos úteis) em ``food99_evento_quarentena``. Não processa pedido nenhum:
o formato do evento e a assinatura ainda não estão confirmados na documentação. Responde 404 enquanto o módulo
``mooduo_food99`` não estiver instalado.

Sem assinatura conferida, qualquer um pode gravar aqui. Por isso o corpo tem limite de tamanho e nada do que
chega é executado; quando a assinatura for confirmada, ela entra antes de gravar.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("mooduo.food99.webhook")
router = APIRouter()

LIMITE_CORPO = 1024 * 1024
CABECALHOS_GUARDADOS = ("content-type", "content-length", "user-agent")


def _instalado(conn) -> bool:
    row = conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_food99' AND state = 'installed'"
                       ).fetchone()
    return bool(row)


@router.post("/integracoes/99food/webhook")
async def food99_evento(request: Request):
    from mooduo import db
    from mooduo.uuid7 import uuid7

    tamanho_declarado = request.headers.get("content-length")
    if tamanho_declarado and tamanho_declarado.isdigit() and int(tamanho_declarado) > LIMITE_CORPO:
        return JSONResponse({"ok": False}, status_code=413)
    # Lê em pedaços e para no limite: sem Content-Length (chunked) o corpo não pode crescer sem controle na memória.
    partes, lido = [], 0
    async for pedaco in request.stream():
        lido += len(pedaco)
        if lido > LIMITE_CORPO:
            return JSONResponse({"ok": False}, status_code=413)
        partes.append(pedaco)
    corpo = b"".join(partes)
    cabecalhos = {k: request.headers[k] for k in CABECALHOS_GUARDADOS if k in request.headers}
    try:
        with db.init_pool().connection() as conn:
            if not _instalado(conn):
                return JSONResponse({"ok": False}, status_code=404)
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                conn.execute("SELECT set_config('mooduo.food99_sistema', '1', true)")
                conn.execute("INSERT INTO food99_evento_quarentena (id, cabecalhos, corpo, tamanho) "
                             "VALUES (%s, %s::jsonb, %s, %s)",
                             (uuid7(), json.dumps(cabecalhos), corpo.decode("utf-8", "replace"), len(corpo)))
    except Exception:  # noqa: BLE001 — a 99Food tenta de novo quando não recebe 2xx
        log.exception("webhook 99food: falha ao guardar o evento")
        return JSONResponse({"ok": False}, status_code=500)
    log.info("webhook 99food: evento guardado (%d bytes)", len(corpo))
    return JSONResponse({"ok": True})
