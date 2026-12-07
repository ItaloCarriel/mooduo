"""Receptor de nuvem **simulado** (stub) — ingestão idempotente de eventos.

Implementa só o essencial do contrato ``POST /sync/v1/events:batch`` (seção C.5):

* ``event_id`` único na inbox da nuvem (``ON CONFLICT DO NOTHING``) ⇒ reenvio = ``duplicate``;
* ``company_id`` do lote, do envelope e do payload precisam bater (``company_mismatch``);
* ``payload_sha256`` conferido;
* versão por agregado monotônica (``skipped_stale`` não sobrescreve).

Segredo (CSC da NFC-e, senhas, tokens) no payload é recusado (``segredo_no_payload``); o que já tinha chegado de
versões antigas do nó é limpo ao subir (``limpar_segredos``).

Ainda NÃO implementa: mTLS, assinatura Ed25519, assinatura de empresas por nó,
descida de eventos (nuvem → nó).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from mooduo import segredos
from mooduo.applog import setup_logging
from mooduo.web.errors import ErrorMiddleware

log = logging.getLogger("mooduo.cloud")

ADMIN_URL = os.getenv("MOODUO_ADMIN_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")
DB_HOST = os.getenv("MOODUO_DB_HOST", "localhost")
DB_PORT = os.getenv("MOODUO_DB_PORT", "5432")
DB_NAME = os.getenv("MOODUO_CLOUD_DB_NAME", "mooduo_cloud")
DB_USER = os.getenv("MOODUO_CLOUD_DB_USER", "mooduo_cloud")
DB_PASSWORD = os.getenv("MOODUO_CLOUD_DB_PASSWORD", "mooduo_cloud")

DDL = """
CREATE TABLE IF NOT EXISTS cloud_inbox (
  event_id          uuid PRIMARY KEY,
  idempotency_key   text NOT NULL UNIQUE,
  node_id           uuid,
  group_id          uuid,
  company_id        uuid NOT NULL,
  event_type        text NOT NULL,
  schema_version    int NOT NULL,
  aggregate_type    text NOT NULL,
  aggregate_id      uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc               text NOT NULL,
  payload           jsonb NOT NULL,
  status            text NOT NULL CHECK (status IN ('applied','skipped_stale')),
  received_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cloud_inbox_company ON cloud_inbox (company_id, received_at);
CREATE TABLE IF NOT EXISTS cloud_aggregate_state (
  aggregate_type text NOT NULL,
  aggregate_id   uuid NOT NULL,
  company_id     uuid NOT NULL,
  last_version   bigint NOT NULL,
  last_event_id  uuid NOT NULL,
  payload        jsonb NOT NULL,
  PRIMARY KEY (aggregate_type, aggregate_id)
);
"""

_pool: ConnectionPool | None = None


def dsn() -> str:
    return f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} user={DB_USER} password={DB_PASSWORD}"


def bootstrap() -> None:
    import time

    for _ in range(60):
        try:
            c = psycopg.connect(ADMIN_URL, autocommit=True)
            break
        except psycopg.OperationalError:
            time.sleep(1.5)
    else:
        raise RuntimeError("PostgreSQL indisponível")
    with c:
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (DB_USER,)).fetchone():
            c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS").format(
                sql.Identifier(DB_USER), sql.Literal(DB_PASSWORD)))
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DB_NAME,)).fetchone():
            c.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                sql.Identifier(DB_NAME), sql.Identifier(DB_USER)))
    with psycopg.connect(dsn(), autocommit=True) as c:
        c.execute(DDL)
        try:
            limpar_segredos(c)
        except Exception as exc:  # noqa: BLE001 — a limpeza não pode impedir a central de subir
            log.error("limpeza de segredos da central não terminou (%s)", type(exc).__name__)


def limpar_segredos(c: psycopg.Connection) -> int:
    """Tira segredos que chegaram em claro de versões antigas do nó (só contagem no log)."""
    n = 0
    for tabela, chave in (("cloud_inbox", "event_id"), ("cloud_aggregate_state", "aggregate_id")):
        for k, tipo, payload in c.execute(
                f"SELECT {chave}, aggregate_type, payload FROM {tabela} WHERE aggregate_type = ANY(%s)",
                (["settings.value", *segredos.CAMPOS_SEGREDO, *segredos.TIPOS_COM_EMBUTIDO],)).fetchall():
            novo, qtd = segredos.limpar_payload(tipo, payload)
            if qtd:
                c.execute(f"UPDATE {tabela} SET payload = %s WHERE {chave} = %s", (Jsonb(novo), k))
                n += 1
    if n:
        log.warning("%s registro(s) da central tinham segredo e foram limpos (contagem)", n)
    return n


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(dsn(), min_size=1, max_size=5, kwargs={"autocommit": True}, open=True)
    return _pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging("cloud")  # logs/cloud.log e logs/cloud-errors.log
    bootstrap()
    pool()
    yield
    global _pool
    if _pool:
        _pool.close()
        _pool = None


app = FastAPI(title="Mooduo Cloud (stub)", lifespan=lifespan)
app.add_middleware(ErrorMiddleware, service="cloud", record_db=False, capture_body=False)


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def ingest_one(conn: psycopg.Connection, batch_company: str | None, node_id: str | None, ev: dict) -> dict:
    eid = ev.get("event_id")
    try:
        cid = ev["company_id"]
        payload = ev["payload"]
        if batch_company and cid != batch_company:
            return {"event_id": eid, "status": "rejected", "reason": "company_mismatch (lote × envelope)"}
        pcid = payload.get("company_id")
        if pcid is not None and pcid != cid:
            return {"event_id": eid, "status": "rejected", "reason": "company_mismatch (envelope × payload)"}
        if hashlib.sha256(canonical(payload).encode()).hexdigest() != ev.get("payload_sha256"):
            return {"event_id": eid, "status": "rejected", "reason": "payload_sha256 inválido"}
        if segredos.payload_tem_segredo((ev.get("aggregate") or {}).get("type", ""), payload):
            return {"event_id": eid, "status": "rejected", "reason": "segredo_no_payload (o nó não pode enviar segredos)"}
        agg = ev["aggregate"]
        with conn.transaction():
            st = conn.execute(
                "SELECT last_version, company_id FROM cloud_aggregate_state WHERE aggregate_type=%s AND aggregate_id=%s FOR UPDATE",
                (agg["type"], agg["id"]),
            ).fetchone()
            if st and str(st[1]) != cid and pcid is not None:
                return {"event_id": eid, "status": "rejected", "reason": "company_mismatch (agregado já pertence a outra empresa)"}
            stale = bool(st and st[0] >= agg["version"])
            row = conn.execute(
                """INSERT INTO cloud_inbox (event_id, idempotency_key, node_id, group_id, company_id, event_type,
                       schema_version, aggregate_type, aggregate_id, aggregate_version, hlc, payload, status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING event_id""",
                (eid, ev["idempotency_key"], node_id, ev.get("group_id"), cid, ev["event_type"],
                 ev["schema_version"], agg["type"], agg["id"], agg["version"], ev["hlc"], Jsonb(payload),
                 "skipped_stale" if stale else "applied"),
            ).fetchone()
            if row is None:
                return {"event_id": eid, "status": "duplicate"}
            if not stale:
                conn.execute(
                    """INSERT INTO cloud_aggregate_state (aggregate_type, aggregate_id, company_id, last_version, last_event_id, payload)
                       VALUES (%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (aggregate_type, aggregate_id) DO UPDATE SET last_version=EXCLUDED.last_version,
                         last_event_id=EXCLUDED.last_event_id, payload=EXCLUDED.payload""",
                    (agg["type"], agg["id"], cid, agg["version"], eid, Jsonb(payload)),
                )
        return {"event_id": eid, "status": "acked"}
    except (KeyError, TypeError) as exc:
        return {"event_id": eid, "status": "rejected", "reason": f"envelope inválido: {exc}"}


@app.post("/sync/v1/events:batch")
async def events_batch(request: Request):
    body = await request.json()
    events = body.get("events") or []
    if len(events) > 500:
        return {"results": [{"event_id": e.get("event_id"), "status": "rejected", "reason": "lote > 500"} for e in events]}
    with pool().connection() as conn:
        results = [ingest_one(conn, body.get("company_id"), body.get("node_id"), ev) for ev in events]
    bad = [r for r in results if r["status"] == "rejected"]
    if bad:
        log.warning("%s evento(s) recusado(s) de %s", len(bad), len(results),
                    extra={"event": "rejected", "node_id": body.get("node_id"), "company_id": body.get("company_id"),
                           "recusados": bad[:20]})
    return {"results": results}


@app.get("/health")
def health():
    with pool().connection() as conn:
        n = conn.execute("SELECT count(*) FROM cloud_inbox").fetchone()[0]
    return {"status": "ok", "events": n}


@app.get("/", response_class=HTMLResponse)
def home():
    with pool().connection() as conn:
        by_company = conn.execute(
            "SELECT company_id, count(*), max(received_at) FROM cloud_inbox GROUP BY 1 ORDER BY 1").fetchall()
        last = conn.execute(
            "SELECT received_at, company_id, event_type, payload->>'nome', status FROM cloud_inbox ORDER BY received_at DESC LIMIT 50"
        ).fetchall()
    rows = "".join(f"<tr><td class=m>{c}</td><td>{n}</td><td>{t:%d/%m %H:%M:%S}</td></tr>" for c, n, t in by_company)
    evs = "".join(f"<tr><td>{t:%d/%m %H:%M:%S}</td><td class=m>{c}</td><td>{e}</td><td>{nm or ''}</td><td>{s}</td></tr>"
                  for t, c, e, nm, s in last)
    return f"""<!doctype html><html lang=pt-BR><meta charset=utf-8><title>Mooduo Nuvem (simulada)</title>
<style>body{{font-family:Inter,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#F6F5F1;color:#1B1D21;max-width:1000px;margin:2rem auto;padding:0 1rem}}
h1{{font-weight:600;letter-spacing:-.01em}} table{{border-collapse:collapse;width:100%;background:#fff;margin-bottom:2rem}}
td,th{{border-bottom:1px solid #E3E1DA;padding:.5rem;text-align:left}} .m{{font-family:'JetBrains Mono',monospace;font-size:.85em}}
.tag{{display:inline-block;background:#E6ECFB;color:#2F5BD3;padding:.2rem .6rem;border-radius:999px}}</style>
<h1>Mooduo · Nuvem <span class=tag>simulada</span></h1>
<p>Eventos recebidos dos nós locais, separados por empresa (company_id). Atualize a página após sincronizar.</p>
<h2>Por empresa</h2><table><tr><th>company_id</th><th>eventos</th><th>último</th></tr>{rows}</table>
<h2>Últimos 50</h2><table><tr><th>quando (UTC)</th><th>company_id</th><th>evento</th><th>nome</th><th>situação</th></tr>{evs}</table></html>"""
