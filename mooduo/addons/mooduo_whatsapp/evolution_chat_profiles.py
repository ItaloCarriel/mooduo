"""Opt-in cached lookup of a contact in an already authorized individual chat.

No network or provider URL from list/poll/avatar routes. No agenda/history import.
Each refresh holds a durable per-account claim; network runs after its transaction.
"""
from __future__ import annotations

import hmac
import logging
import os
import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from mooduo import db
from mooduo.orm import Environment

from . import evolution_chat_profile_transport as transport

FLAG = "MOODUO_WA_EVOLUTION_CHAT_PROFILE"
MAX_CACHED = 64
RATE = 10
CLEANUP_INTERVAL = 60
CLEANUP_MAX_AGE = 120
_last_cleanup = None
log = logging.getLogger(__name__)


def cleanup_company():
    try:
        raw = os.getenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", "")
        company = UUID(raw)
        return company if str(company) == raw else None
    except (ValueError, TypeError):
        return None


def enabled():
    last = _last_cleanup
    company = cleanup_company()
    return (os.getenv(FLAG) == "1" and company is not None and last is not None
            and last[0] == company and 0 <= time.monotonic() - last[1] < CLEANUP_MAX_AGE)


def cleanup_loop(stop):
    """Dedicated retention worker; never starts any ERP scheduler or relay."""
    global _last_cleanup
    _last_cleanup = None
    try:
        while not stop.is_set():
            company = cleanup_company()
            try:
                _last_cleanup = (company, time.monotonic()) if company and purge() else None
            except Exception:  # no profile, provider data or credentials in logs
                _last_cleanup = None
                log.error("Limpeza do cache de perfis pendente")
            if stop.wait(CLEANUP_INTERVAL):
                break
    finally:
        _last_cleanup = None


@dataclass(frozen=True, repr=False)
class Claim:
    company: UUID
    account: UUID
    conversation: UUID
    number: str
    account_ref: str
    origin: str
    instance: str
    key: str
    token: UUID


def _context(env, conversation, *, lock):
    from . import evolution_chat as C

    if not enabled():
        raise C.ChatErro("Perfil externo indisponível.")
    C._admin(env)
    url, key, instance = C._config(env)
    account = C._conta(env, lock=lock)
    cv = C._conversa(env, conversation, account[0], lock=lock) if account else None
    if not cv:
        raise C.ChatErro("Conversa indisponível.")
    return account, cv, C.provider.origin(url), instance, key


def _delete_expired(env, account):
    # Retain a timed-out attempt as negative cache for the rate window. Do not
    # erase its accounting at lease expiry or let a late child publish.
    env.conn.execute(
        """UPDATE wa_evo_perfil_cache SET estado='indisponivel',
           expira_em=consultado_em+interval '10 minutes'
           WHERE company_id=%s AND conta_id=%s AND estado='consultando'
             AND expira_em<=clock_timestamp() AND consultado_em+interval '10 minutes'>clock_timestamp()""",
        (env.company_id, account))
    env.conn.execute(
        """DELETE FROM wa_evo_perfil_cache WHERE company_id=%s AND conta_id=%s
           AND expira_em <= clock_timestamp()""", (env.company_id, account))


def reserve(env, conversation):
    account, cv, origin, instance, key = _context(env, conversation, lock=True)
    aid, ref = account[0], account[1]
    _delete_expired(env, aid)
    # Serialize by the account row; the unique partial index is a second boundary.
    if env.conn.execute(
        """SELECT 1 FROM wa_evo_perfil_cache WHERE company_id=%s AND conta_id=%s
           AND (conversa_id=%s OR estado='consultando') LIMIT 1""",
        (env.company_id, aid, conversation)).fetchone():
        return None
    count, recent = env.conn.execute(
        """SELECT count(*),count(*) FILTER(WHERE consultado_em > clock_timestamp()-interval '1 minute')
           FROM wa_evo_perfil_cache WHERE company_id=%s AND conta_id=%s""", (env.company_id, aid)).fetchone()
    if count >= MAX_CACHED or recent >= RATE:
        return None
    token = uuid4()
    env.conn.execute(
        """INSERT INTO wa_evo_perfil_cache
           (company_id,conta_id,conversa_id,contato,estado,token,expira_em)
           VALUES (%s,%s,%s,%s,'consultando',%s,clock_timestamp()+interval '25 seconds')""",
        (env.company_id, aid, conversation, cv[0], token))
    return Claim(env.company_id, aid, conversation, cv[0], ref, origin, instance, key, token)


def resolve(claim):
    try:
        name, data = transport.snapshot(claim.origin, claim.instance, claim.number,
                                        claim.key, claim.account_ref)
        return _safe_value(claim.number, name, data)
    except Exception:  # noqa: BLE001 — never log key, payload or URL
        return "", None


def _safe_value(number, name, data):
    name = transport.sanitize_name(name, number)
    try:
        if data is None or len(data) > transport.MAX_RESULT:
            data = None
        else:
            data = transport.validate_image("image/png", data)[1]
            if max(transport.image_size("image/png", data)) > 192:
                data = None
    except (transport.Unavailable, TypeError, ValueError):
        data = None
    return name, data


def _matches(env, claim, *, lock):
    account, cv, origin, instance, key = _context(env, claim.conversation, lock=lock)
    return ((env.company_id, account[0], account[1], cv[0], origin, instance) ==
            (claim.company, claim.account, claim.account_ref, claim.number, claim.origin, claim.instance)
            and hmac.compare_digest(key.encode(), claim.key.encode()))


def confirm(env, claim):
    return _matches(env, claim, lock=False) and bool(env.conn.execute(
        """SELECT 1 FROM wa_evo_perfil_cache WHERE company_id=%s AND conta_id=%s AND conversa_id=%s
           AND token=%s AND estado='consultando' AND expira_em>clock_timestamp()""",
        (claim.company, claim.account, claim.conversation, claim.token)).fetchone())


def finish(env, claim, result):
    # Fresh local account/user/company authorization after external I/O; never write
    # a result into a re-paired account, changed contact or expired fenced claim.
    if not _matches(env, claim, lock=True):
        return False
    name, data = _safe_value(claim.number, *result)
    estado = "disponivel" if name or data else "indisponivel"
    ttl = "1 hour" if estado == "disponivel" else "10 minutes"
    return env.conn.execute(
        """UPDATE wa_evo_perfil_cache SET estado=%s,nome=%s,foto_png=%s,
           expira_em=consultado_em+%s::interval
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND contato=%s
             AND token=%s AND estado='consultando' AND expira_em>clock_timestamp() RETURNING token""",
        (estado, name or None, data, ttl, claim.company, claim.account,
         claim.conversation, claim.number, claim.token)).fetchone() is not None


def cached(env, account, ids):
    """Caller already performed active-account and admin checks. No writes/network."""
    if not enabled() or not ids:
        return {}
    rows = env.conn.execute(
        """SELECT conversa_id,nome,foto_png IS NOT NULL,token,estado FROM wa_evo_perfil_cache
           WHERE company_id=%s AND conta_id=%s AND conversa_id=ANY(%s)
             AND expira_em>clock_timestamp()""",
        (env.company_id, account, ids)).fetchall()
    return {row[0]: (row[1] or "", row[2], row[3] if row[2] else None, row[4]) for row in rows}


def photo(env, account, conversation):
    if not enabled():
        return None
    row = env.conn.execute(
        """SELECT foto_png FROM wa_evo_perfil_cache WHERE company_id=%s AND conta_id=%s
           AND conversa_id=%s AND estado='disponivel' AND expira_em>clock_timestamp()""",
        (env.company_id, account, conversation)).fetchone()
    return ("image/png", bytes(row[0])) if row and row[0] else None


def purge():
    """Retention only; direct scoped SQL avoids all ORM open/close hooks."""
    company = cleanup_company()
    if company is None:
        return False
    with db.init_pool().connection(timeout=3) as conn, conn.transaction():
        conn.execute("SET LOCAL lock_timeout='2s'")
        conn.execute("SET LOCAL statement_timeout='5s'")
        Environment(conn, user_id=None, company_id=company, company_ids=[company]).apply_db_context()
        if not conn.execute("SELECT to_regclass('wa_evo_perfil_cache') IS NOT NULL").fetchone()[0]:
            return False
        conn.execute(
            """UPDATE wa_evo_perfil_cache SET estado='indisponivel',
               expira_em=consultado_em+interval '10 minutes'
               WHERE company_id=%s AND estado='consultando' AND expira_em<=clock_timestamp()
                 AND consultado_em+interval '10 minutes'>clock_timestamp()""", (company,))
        conn.execute(
            """DELETE FROM wa_evo_perfil_cache p WHERE p.company_id=%s
              AND (p.expira_em<=clock_timestamp() OR NOT EXISTS (
                SELECT 1 FROM wa_evo_conta a WHERE a.company_id=p.company_id AND a.id=p.conta_id AND a.ativo))""",
            (company,))
    return True
