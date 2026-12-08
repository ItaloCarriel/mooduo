"""Servidor do receptor: ``uvicorn mooduo.addons.mooduo_sync_receptor.app:app`` na instalação central.

Fica fora de ``mooduo/web/app.py`` de propósito (a rota no app principal é decisão do Italo). Usa o banco da
instalação (``MOODUO_DATABASE_URL``/configuração padrão) com o módulo ``mooduo_sync_receptor`` instalado.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request

from mooduo import db
from mooduo.config import settings

from .receptor import receber_lote

log = logging.getLogger("mooduo.receptor")
app = FastAPI(title="Mooduo · receptor de sincronização")


@app.post("/sync/v1/events:batch")
async def events_batch(request: Request):
    body = await request.json()
    with db.init_pool(settings).connection() as conn:     # autocommit: cada evento na própria transação
        res = receber_lote(conn, body)
    bad = [r for r in res["results"] if r["status"] == "rejected"]
    if bad:
        log.warning("%s evento(s) recusado(s) de %s", len(bad), len(res["results"]),
                    extra={"event": "rejected", "node_id": body.get("node_id"), "company_id": body.get("company_id"),
                           "recusados": bad[:20]})
    return res


@app.get("/health")
def health():
    return {"status": "ok"}
