"""mooduo_sync — outbox transacional e relay para a nuvem.

Cada ``create_batch``/``write`` de um modelo com ``_sync_publish`` chama
``_outbox_hook`` **na mesma transação**: não existe documento sem evento nem
evento sem documento.
"""

from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import logging
import uuid
from typing import Any

import httpx
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from mooduo import clock, segredos
from mooduo.orm import AccessError, Model, fields, post_write_hooks, registry
from mooduo.uuid7 import uuid7

log = logging.getLogger("mooduo.sync")
SCHEMA_VERSION = 1
ENVELOPE_VERSION = 1


def _json_default(o: Any):
    if isinstance(o, (uuid.UUID, decimal.Decimal)):
        return str(o)
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    raise TypeError(f"não serializável: {type(o).__name__}")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, default=_json_default, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def idempotency_key(aggregate_type: str, aggregate_id: uuid.UUID, version: int, geracao: int | None = None) -> str:
    """``tipo:id:v<versão>``; com a geração do banco (F5, Etapa 11b), ``tipo:id:g<geração>:v<versão>``.

    Geração ausente ou zero = a chave de sempre: quem já recebeu os eventos não vê chave nova."""
    if geracao:
        return f"{aggregate_type}:{aggregate_id}:g{int(geracao)}:v{version}"
    return f"{aggregate_type}:{aggregate_id}:v{version}"


def fonte(node_id, codigo_numeracao: str | None = None, geracao: int | None = None) -> dict:
    """``source`` do envelope: o nó, o código de numeração dele (Etapa 11a) e, opcional, a geração do banco."""
    src = {"node_id": str(node_id) if node_id else None, "codigo_numeracao": codigo_numeracao}
    if geracao:
        src["geracao"] = int(geracao)
    return src


class Outbox(Model):
    _name = "sync.outbox"
    _description = "Evento de sincronização pendente"
    _order = "seq desc"
    _rec_name = "event_type"
    _company_scoped = True

    seq = fields.Integer(readonly=True)
    event_id = fields.UUID(required=True)
    idempotency_key = fields.Char(required=True)
    company_id = fields.Many2one("core.company", required=True)
    event_type = fields.Char(required=True)
    schema_version = fields.Integer(required=True)
    aggregate_type = fields.Char(required=True)
    aggregate_id = fields.UUID(required=True)
    aggregate_version = fields.Integer(required=True)
    hlc = fields.Char(required=True)
    payload = fields.Json(required=True)
    payload_sha256 = fields.Char(required=True)
    created_at = fields.Datetime(readonly=True)
    status = fields.Char(default="pending")
    attempts = fields.Integer(readonly=True)
    next_attempt_at = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True)
    acked_at = fields.Datetime(readonly=True)

    def _prepare_row(self, row: dict) -> dict:
        # id da tabela é 'seq' (identidade); não há coluna 'id'.
        row = super()._prepare_row(row)
        row.pop("id", None)
        return row

    def _compute_display_name(self):
        for e in self:
            e.display_name = f"#{e.seq} {e.event_type}"

    def envelope(self, group_id: uuid.UUID | None, node_id: uuid.UUID | None,
                 codigo_numeracao: str | None = None, geracao: int | None = None) -> dict:
        e = self._records[0]
        return {
            "envelope_version": ENVELOPE_VERSION,
            "event_id": str(e["event_id"]),
            "idempotency_key": e["idempotency_key"],
            "event_type": e["event_type"],
            "schema_version": e["schema_version"],
            "company_id": str(e["company_id"]),
            "group_id": str(group_id) if group_id else None,
            "source": fonte(node_id, codigo_numeracao, geracao),
            "aggregate": {"type": e["aggregate_type"], "id": str(e["aggregate_id"]),
                          "version": e["aggregate_version"]},
            "hlc": e["hlc"],
            "occurred_at": e["created_at"].isoformat() if e.get("created_at") else None,
            "payload_sha256": bytes(e["payload_sha256"]).hex() if isinstance(e["payload_sha256"], (bytes, memoryview)) else e["payload_sha256"],
            "payload": e["payload"],
        }


# A tabela sync_outbox não tem coluna "id": tira o campo herdado.
Outbox._fields.pop("id", None)


def _publica_para(modelo, env, company_id) -> bool:
    """O modelo pode limitar a publicação por empresa (``_sync_publica_para``): ex.: só empresas de certos ramos."""
    pode = getattr(modelo, "_sync_publica_para", None)
    return True if pode is None else bool(pode(env, company_id))


def _republicar_pai(records: Model, destino: tuple) -> None:
    """Linha embutida mudou (``_sync_pai = (modelo_pai, campo)``): o evento do pai leva as linhas, então o pai é regravado
    (versão + 1) e publica de novo. Só para as empresas em que o pai publica."""
    modelo_pai, campo = destino
    pai = registry.get(modelo_pai)
    if pai is None or not getattr(pai, "_sync_publish", False):
        return
    env = records.env
    ids: list = []
    for rec in records:
        r = rec._records[0]
        pid = r.get(campo)
        cid = r.get("company_id") or env.company_id
        if pid and pid not in ids and _publica_para(pai, env, cid):
            ids.append(pid)
    if ids:
        env[modelo_pai].browse(ids).write({})


# Chaves de settings_value que nunca saem pela sincronização (segredos guardados em tabela própria, fora da sync).
# Só estas chaves: o comportamento das demais configurações não muda.
SETTINGS_LOCAIS = frozenset({"servicos.wa_token", "servicos.wa_chave"})


def _settings_local(records: Model, rec) -> bool:
    if records._name != "settings.value":
        return False
    return rec._records[0].get("key") in SETTINGS_LOCAIS


def _outbox_hook(records: Model, action: str) -> None:
    destino = getattr(records, "_sync_pai", None)
    if destino and records:
        _republicar_pai(records, destino)
        return
    if not getattr(records, "_sync_publish", False) or not records:
        return
    env = records.env
    rows = []
    for rec in records:
        if _settings_local(records, rec):
            continue                                 # segredo local (ex.: token do WhatsApp): nunca publicado
        payload = json.loads(canonical_json(rec._sync_payload()))
        payload, _n = segredos.limpar_payload(records._name, payload)   # segredo nunca entra no envelope
        r = rec._records[0]
        cid = r.get("company_id") or env.company_id  # cadastro global: empresa que originou
        if cid is None:
            raise AccessError("evento de sincronização sem empresa ativa")
        if not _publica_para(records, env, cid):
            continue                                 # empresa de um ramo que não sincroniza (ex.: oficina)
        version = r.get("version") or 1
        rows.append({
            "event_id": uuid7(),
            "idempotency_key": idempotency_key(records._name, r["id"], version),
            "company_id": cid,
            "event_type": f"{records._name}.{action}",
            "schema_version": SCHEMA_VERSION,
            "aggregate_type": records._name,
            "aggregate_id": r["id"],
            "aggregate_version": version,
            "hlc": r.get("hlc") or clock.hlc(env.node_tag),
            "payload": payload,
            "payload_sha256": hashlib.sha256(canonical_json(payload).encode()).digest(),
        })
    if rows:
        env["sync.outbox"].create_batch(rows)


if _outbox_hook not in post_write_hooks:
    post_write_hooks.append(_outbox_hook)


# ---------------------------------------------------------------------------
# Relay (nó → nuvem). Usa SELECT … FOR UPDATE SKIP LOCKED: não bloqueia o PDV.
# ---------------------------------------------------------------------------
def node_company_ids(conn) -> list[uuid.UUID]:
    return [r[0] for r in conn.execute("SELECT company_id FROM sync_node_company ORDER BY company_id")]


def relay_once(conn, cloud_url: str, *, batch_size: int = 500, timeout: float = 5.0) -> dict:
    """Envia um lote de eventos pendentes. Retorna contagem por resultado.

    Roda com ``allowed_company_ids`` = empresas assinadas pelo nó. Lotes são
    separados por empresa (o relay nunca mistura company_id num mesmo POST).
    """
    from mooduo.db import codigo_numeracao, node_identity

    node_id, _tag = node_identity(conn)
    codigo_no = codigo_numeracao(conn)
    cids = node_company_ids(conn)
    summary = {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0, "erro": None}
    if not cids:
        return summary
    with conn.transaction():
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                     ("{" + ",".join(map(str, cids)) + "}",))
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """SELECT o.*, c.group_id FROM sync_outbox o JOIN core_company c ON c.id = o.company_id
                    WHERE o.status = 'pending' AND o.next_attempt_at <= now()
                    ORDER BY o.seq LIMIT %s FOR UPDATE OF o SKIP LOCKED""",
                (batch_size,),
            )
            rows = cur.fetchall()
        if not rows:
            return summary
        for r in rows:                       # evento gravado por versão antiga do nó: segredo não sai
            limpo, n = segredos.limpar_payload(r["aggregate_type"], r["payload"])
            if n:
                r["payload"] = limpo
                r["payload_sha256"] = hashlib.sha256(canonical_json(limpo).encode()).digest()
                conn.execute("UPDATE sync_outbox SET payload = %s, payload_sha256 = %s WHERE seq = %s",
                             (Jsonb(limpo), r["payload_sha256"], r["seq"]))
        by_company: dict[uuid.UUID, list[dict]] = {}
        for r in rows:
            by_company.setdefault(r["company_id"], []).append(r)
        for cid, items in by_company.items():
            envelopes = []
            for r in items:
                group_id = r.pop("group_id")
                rec = Outbox.__new__(Outbox)
                object.__setattr__(rec, "_records", [r])
                envelopes.append(Outbox.envelope(rec, group_id, node_id, codigo_no))
            try:
                resp = httpx.post(
                    f"{cloud_url.rstrip('/')}/sync/v1/events:batch",
                    content=canonical_json({"node_id": str(node_id), "company_id": str(cid), "events": envelopes}),
                    headers={"content-type": "application/json"},
                    timeout=timeout,
                )
                resp.raise_for_status()
                results = {x["event_id"]: x for x in resp.json()["results"]}
            except Exception as exc:  # sem internet: "operando local", sem erro para o operador
                msg = f"{type(exc).__name__}: {exc}"[:500]
                summary["erro"] = msg
                conn.execute(
                    """UPDATE sync_outbox SET attempts = attempts + 1, last_error = %s,
                         next_attempt_at = now() + make_interval(secs => least(300, 2 ^ least(attempts, 8)))
                       WHERE seq = ANY(%s)""",
                    (msg, [r["seq"] for r in items]),
                )
                continue
            for r in items:
                res = results.get(str(r["event_id"]), {"status": "rejected", "reason": "sem resposta"})
                summary["enviados"] += 1
                st = res["status"]
                if st in ("acked", "duplicate"):
                    summary[st] += 1
                    conn.execute(
                        "UPDATE sync_outbox SET status='acked', acked_at=now(), attempts=attempts+1, last_error=NULL WHERE seq=%s",
                        (r["seq"],),
                    )
                    tbl = r["aggregate_type"].replace(".", "_")
                    if tbl in ("core_produto", "core_parceiro", "settings_value"):
                        conn.execute(
                            f"UPDATE {tbl} SET sync_status='synced', cloud_synced_at=now() "
                            "WHERE id=%s AND version=%s",
                            (r["aggregate_id"], r["aggregate_version"]),
                        )
                else:
                    summary["rejected"] += 1
                    conn.execute(
                        "UPDATE sync_outbox SET status='rejected', attempts=attempts+1, last_error=%s WHERE seq=%s",
                        (res.get("reason"), r["seq"]),
                    )
    return summary


def outbox_stats(conn, company_ids) -> dict:
    with conn.transaction():
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                     ("{" + ",".join(map(str, company_ids)) + "}",))
        rows = conn.execute("SELECT status, count(*) FROM sync_outbox GROUP BY status").fetchall()
    return {s: n for s, n in rows}
