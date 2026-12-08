"""Entrada dos eventos dos nós na instalação central (plano contábil, Etapa 11a).

O mesmo código roda na instância de nuvem do cliente e, até ela existir, na instalação principal. Porta o
``ingest_one`` do ``cloud_stub`` (deduplicação por ``event_id``, empresa, sha256, versão por agregado) e
responde no mesmo formato (``{"status": "acked"|"duplicate"|"rejected", "reason": …}``), então o relay do nó
não muda. A mais, a rede de segurança do número do lançamento:

* ``codigo_numeracao_duplicado``: outro nó do grupo já usa o mesmo código de numeração;
* ``nome_duplicado``: ``fin.movimento`` com ``nome`` que já existe na empresa com outro ``aggregate_id``.

Recusado volta ao nó (``sync_outbox.status = 'rejected'`` com o motivo); nada é renumerado.
A geração do banco (``source.geracao``, opcional, ausente = 0) já é gravada para a Etapa 11b.
"""

from __future__ import annotations

import hashlib
import json

import psycopg
from psycopg.types.json import Jsonb

from mooduo import segredos

LIMITE_LOTE = 500


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _empresa(conn: psycopg.Connection, company_id: str) -> None:
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + company_id + "}",))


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
        src = ev.get("source") or {}
        no_origem = src.get("node_id") or node_id
        codigo = src.get("codigo_numeracao")
        geracao = int(src.get("geracao") or 0)
        group_id = ev.get("group_id")
        with conn.transaction():
            _empresa(conn, cid)
            if codigo and group_id and no_origem:
                conn.execute(
                    """INSERT INTO receptor_node_codigo (group_id, codigo_numeracao, node_id) VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING""", (group_id, codigo, no_origem))
                dono = conn.execute("SELECT node_id FROM receptor_node_codigo WHERE group_id=%s AND codigo_numeracao=%s",
                                    (group_id, codigo)).fetchone()
                if dono and str(dono[0]) != str(no_origem):
                    return {"event_id": eid, "status": "rejected",
                            "reason": f"codigo_numeracao_duplicado: {codigo} já é de outro nó do grupo"}
            st = conn.execute(
                "SELECT last_version, company_id FROM receptor_aggregate_state WHERE aggregate_type=%s AND aggregate_id=%s FOR UPDATE",
                (agg["type"], agg["id"]),
            ).fetchone()
            if st and str(st[1]) != cid and pcid is not None:
                return {"event_id": eid, "status": "rejected", "reason": "company_mismatch (agregado já pertence a outra empresa)"}
            nome = payload.get("nome") if agg["type"] == "fin.movimento" else None
            if nome:
                outro = conn.execute(
                    """SELECT aggregate_id FROM receptor_aggregate_state
                        WHERE aggregate_type = 'fin.movimento' AND company_id = %s AND payload->>'nome' = %s
                          AND aggregate_id <> %s LIMIT 1""", (cid, nome, agg["id"])).fetchone()
                if outro:
                    return {"event_id": eid, "status": "rejected",
                            "reason": f"nome_duplicado: {nome} já existe na empresa em outro lançamento"}
            stale = bool(st and st[0] >= agg["version"])
            row = conn.execute(
                """INSERT INTO receptor_inbox (event_id, idempotency_key, node_id, codigo_numeracao, geracao, group_id,
                       company_id, event_type, schema_version, aggregate_type, aggregate_id, aggregate_version, hlc,
                       payload, status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING event_id""",
                (eid, ev["idempotency_key"], no_origem, codigo, geracao, group_id, cid, ev["event_type"],
                 ev["schema_version"], agg["type"], agg["id"], agg["version"], ev["hlc"], Jsonb(payload),
                 "skipped_stale" if stale else "applied"),
            ).fetchone()
            if row is None:
                return {"event_id": eid, "status": "duplicate"}
            if not stale:
                conn.execute(
                    """INSERT INTO receptor_aggregate_state (aggregate_type, aggregate_id, company_id, geracao,
                           last_version, last_event_id, payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (aggregate_type, aggregate_id) DO UPDATE SET last_version=EXCLUDED.last_version,
                         last_event_id=EXCLUDED.last_event_id, payload=EXCLUDED.payload, geracao=EXCLUDED.geracao""",
                    (agg["type"], agg["id"], cid, geracao, agg["version"], eid, Jsonb(payload)),
                )
        return {"event_id": eid, "status": "acked"}
    except (KeyError, TypeError, ValueError) as exc:
        return {"event_id": eid, "status": "rejected", "reason": f"envelope inválido: {exc}"}
    except psycopg.errors.UniqueViolation:
        return {"event_id": eid, "status": "rejected", "reason": "nome_duplicado (índice do receptor)"}


def receber_lote(conn: psycopg.Connection, body: dict) -> dict:
    """``POST /sync/v1/events:batch``: o mesmo contrato do cloud_stub. Devolve ``{"results": [...]}``."""
    events = body.get("events") or []
    if len(events) > LIMITE_LOTE:
        return {"results": [{"event_id": e.get("event_id"), "status": "rejected", "reason": f"lote > {LIMITE_LOTE}"}
                            for e in events]}
    # Dentro de uma transação de quem chamou (testes), o set_config por empresa vazaria: devolve o de antes.
    antes = conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
    try:
        return {"results": [ingest_one(conn, body.get("company_id"), body.get("node_id"), ev) for ev in events]}
    finally:
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (antes or "{}",))
