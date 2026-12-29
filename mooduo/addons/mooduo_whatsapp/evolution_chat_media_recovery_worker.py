"""Opt-in recovery of new authenticated Evolution image/audio events.

One pinned company/account, bounded queue and no backfill. Credentials and
provider metadata are not logged, persisted, or exposed to callers. All
provider reads happen after the transaction holding the account lock exits.
"""
from __future__ import annotations

import hmac
import logging
import time
import urllib.request

from mooduo import db

from . import evolution_chat as chat
from . import evolution_chat_media_queue_lab as queue
from . import evolution_chat_media_recovery_lab as proof
from . import evolution_chat_media_recovery_transport_lab as recovery
from . import evolution_chat_transport as provider

log = logging.getLogger(__name__)
INTERVAL = 30


def enqueue_authenticated(env, conversation, item, identity, payload):
    """Called only after a new authenticated item and unavailable media row.

    An optional queue failure cannot undo receipt of the message itself.
    A savepoint isolates the queue operation from the enclosing webhook.
    """
    company = queue.runtime_company()
    if company is None or company != env.company_id:
        return False
    try:
        evidence = proof.evidence_from_authenticated_event(identity, payload, now=int(time.time()))
        if evidence is None:
            return False
        with env.conn.transaction():
            return queue.reservar_evento(env, conversation, item, evidence)
    except Exception:  # noqa: BLE001 — no payload or credentials in logs
        log.warning("Fila de recuperação de mídia indisponível")
        return False


def _configured(env):
    """Read only the pinned account descriptor and current credentials."""
    url, key, instance = chat._config(env)
    account = chat._conta(env)
    if not account:
        return None
    row = env.conn.execute(
        """SELECT provider_id,origin FROM wa_evo_conta
           WHERE company_id=%s AND id=%s AND ativo""", (env.company_id, account[0])).fetchone()
    if not row or row[1] != provider.origin(url) or instance != account[3]:
        return None
    identity = provider.Identidade(row[1], instance, row[0], account[2], account[1])
    return identity, key


def _fresh(company):
    return db.pooled_env(user_id=None, company_id=company, company_ids=[company])


def tick(company, stop, *, env_factory=None, abrir=None, now=None):
    """At most one claimed item, without lock or open DB transaction during I/O.

    Dependencies are injectable only in process for synthetic tests. Production
    constructs a no-proxy, no-redirect opener. A changed credential, metadata,
    binding, expired lease, disabled flag or shutdown fails closed.
    """
    if queue.runtime_company() != company or stop.is_set():
        return False
    env_factory = env_factory or (lambda: _fresh(company))
    abrir = abrir or urllib.request.build_opener(
        urllib.request.ProxyHandler({}), provider.SemRedirect()).open
    now = now or (lambda: int(time.time()))
    with env_factory() as env:
        config = _configured(env)
        if not config:
            return False
        identity, key = config
        queue.limpar_expirados(env, identity)
        ticket = queue.reservar_proximo(env, identity)
    if not ticket or stop.is_set():
        return False

    def same_binding():
        if stop.is_set() or queue.runtime_company() != company:
            return False
        with env_factory() as env:
            fresh = _configured(env)
            return bool(fresh and fresh[0] == identity
                        and hmac.compare_digest(fresh[1], key)
                        and queue.vinculo_valido(env, ticket))

    def authenticate():
        if not same_binding():
            return None
        # same_binding closes its transaction before contacting the provider.
        return provider.verificar(identity.origin, key, identity.instancia, abrir=abrir)

    result = recovery.recover_event_lab(ticket.evidence, key, now=now(),
                                        abrir=abrir, authenticate=authenticate,
                                        same_binding=same_binding)
    if not same_binding():
        return False
    with env_factory() as env:
        # Acquire and revalidate the fence before checking current credentials.
        if not queue.vinculo_valido(env, ticket):
            return False
        fresh = _configured(env)
        if (stop.is_set() or queue.runtime_company() != company or not fresh or fresh[0] != identity
                or not hmac.compare_digest(fresh[1], key)):
            return False
        return queue.concluir(env, ticket, result)


def loop(stop):
    """Separate bounded poll; never runs business automations or sends."""
    while not stop.is_set():
        company = queue.runtime_company()
        if company is not None:
            try:
                tick(company, stop)
            except Exception:  # noqa: BLE001 — no exception/body/credential logging
                log.warning("Recuperação de mídia Evolution pendente")
        if stop.wait(INTERVAL):
            break
