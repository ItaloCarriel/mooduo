"""Explicit single-item recovery using independent proof retained at original webhook.

No historical backfill, provider-derived digest, URL, credential or file content is
accepted here. 48 hours / 128 proofs per account; one explicit attempt per item.
The caller must commit the short reservation transaction before contacting Evolution.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from uuid import UUID, uuid4

from . import evolution_chat as chat
from . import evolution_chat_media as media
from . import evolution_chat_media_queue_lab as queue
from . import evolution_chat_media_recovery_lab as lab
from . import evolution_chat_transport as provider

FLAG = "MOODUO_WA_EVOLUTION_CHAT_MEDIA_SELECTED"
MAX_AGE = 48 * 60 * 60
# The automatic job has expired at 15 min, including its lease. Wait one extra
# minute before offering an explicit historical attempt; no overlap for this item.
MIN_AGE = 16 * 60
MAX_PROOFS = 128
MAX_REQUESTS_HOUR = 4


def runtime_company():
    return queue.runtime_company() if os.getenv(FLAG) == "1" else None


def _set_scope(env, company):
    env.conn.execute("SELECT set_config('mooduo.evo_midia_sel_empresa',%s,true)", (str(company),))


def _table(env):
    return bool(env.conn.execute("SELECT to_regclass('wa_evo_media_selected') IS NOT NULL").fetchone()[0])


def _worker_scope(env, identity):
    if runtime_company() != env.company_id or not _table(env):
        return None
    scope = queue._scope(env, identity)
    if scope:
        _set_scope(env, scope[0])
    return scope


def _operator_scope(env, *, lock=False):
    chat._admin(env)
    if runtime_company() != env.company_id or not _table(env):
        raise chat.ChatErro("Recuperação de mídia indisponível.")
    chat._config(env)
    account = chat._conta(env, lock=lock)
    if not account:
        raise chat.ChatErro("Recuperação de mídia indisponível.")
    row = env.conn.execute(
        "SELECT provider_id,origin FROM wa_evo_conta WHERE company_id=%s AND id=%s AND ativo",
        (env.company_id, account[0])).fetchone()
    if not row:
        raise chat.ChatErro("Recuperação de mídia indisponível.")
    identity = provider.Identidade(row[1], account[3], row[0], account[2], account[1])
    _set_scope(env, env.company_id)
    return env.company_id, account[0], identity


def _admin_atual(env, uid):
    if not uid:
        return False
    user = env.conn.execute(
        "SELECT company_id FROM core_user WHERE id=%s AND ativo AND is_admin FOR SHARE", (uid,)).fetchone()
    if not user:
        return False
    if user[0] == env.company_id:
        return True
    return bool(env.conn.execute(
        "SELECT 1 FROM core_user_company WHERE user_id=%s AND company_id=%s FOR SHARE",
        (uid, env.company_id)).fetchone())


def _binding(e):
    # The immutable account + item context is part of the original authenticated
    # proof, without duplicating its phone, message ID or provider identifiers.
    a = e.account
    return hashlib.sha256(json.dumps([
        a.origin, a.instancia, a.provider_id, a.owner_ref, a.conta_ref,
        e.message_id, e.number, e.from_me, e.timestamp, e.kind, e.mime, e.length, e.sha256.hex(),
    ], separators=(",", ":"), ensure_ascii=True).encode()).digest()


def reter(env, conversa, item, evidence):
    """Only called for a newly inserted authenticated event; never from a read or replay."""
    if not queue._valid_evidence(evidence):
        return False
    scope = _worker_scope(env, evidence.account)
    if not scope:
        return False
    cid, aid = scope
    current = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s
           AND estado IN ('evidencia','pendente','reservado') AND expira_em>clock_timestamp()""", scope).fetchone()[0]
    if current >= MAX_PROOFS:
        return False
    kind = media.TYPES[evidence.kind][0]
    return bool(env.conn.execute(
        """WITH stamp AS (SELECT clock_timestamp() AS ts)
           INSERT INTO wa_evo_media_selected(item_id,company_id,conta_id,conversa_id,nonce,sha256,
             tamanho,mime,vinculo_sha256,capturado_em,expira_em)
           SELECT i.id,i.company_id,i.conta_id,i.conversa_id,%s,%s,%s,%s,%s,stamp.ts,
                  i.criada_em+interval '48 hours'
           FROM wa_evo_item i JOIN wa_evo_conversa c
             ON (c.company_id,c.conta_id,c.id)=(i.company_id,i.conta_id,i.conversa_id)
           JOIN wa_evo_media m ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=
             (i.company_id,i.conta_id,i.conversa_id,i.id)
           JOIN wa_evo_conta a ON (a.company_id,a.id)=(i.company_id,i.conta_id)
           CROSS JOIN stamp
           WHERE (i.company_id,i.conta_id,i.conversa_id,i.id)=(%s,%s,%s,%s)
             AND i.direcao=%s AND i.id_externo=%s AND c.contato=%s AND i.criada_em=to_timestamp(%s)
             AND i.criada_em>=a.vinculado_em AND i.criada_em<=stamp.ts
             AND i.criada_em+interval '15 minutes'>=stamp.ts AND a.ativo
             AND m.estado='indisponivel' AND m.tipo=%s
           ON CONFLICT(item_id) DO NOTHING RETURNING item_id""",
        (uuid4(), evidence.sha256, evidence.length, evidence.mime, _binding(evidence),
         cid, aid, conversa, item, "saida_externa" if evidence.from_me else "entrada",
         evidence.message_id, evidence.number, evidence.timestamp, kind)).fetchone())


def _rows(env, scope, conversa, items):
    # All ids come from the authorized conversation shown by the existing ledger,
    # or from a single explicit request; no provider or historical scan.
    return env.conn.execute(
        """SELECT j.item_id,j.estado,j.nonce,j.sha256,j.tamanho,j.mime,j.vinculo_sha256,
                  j.capturado_em,j.expira_em,j.solicitado_por,j.solicitado_em,j.reservado_em,j.lease_ate,j.token,
                  i.id_externo,c.contato,i.direcao,extract(epoch from i.criada_em)::bigint,m.tipo,m.estado,
                  clock_timestamp()
           FROM wa_evo_media_selected j JOIN wa_evo_item i
             ON (i.company_id,i.conta_id,i.conversa_id,i.id)=(j.company_id,j.conta_id,j.conversa_id,j.item_id)
           JOIN wa_evo_conversa c ON (c.company_id,c.conta_id,c.id)=(j.company_id,j.conta_id,j.conversa_id)
           JOIN wa_evo_media m ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=
             (j.company_id,j.conta_id,j.conversa_id,j.item_id)
           JOIN wa_evo_conta a ON (a.company_id,a.id)=(j.company_id,j.conta_id)
           WHERE j.company_id=%s AND j.conta_id=%s AND j.conversa_id=%s AND j.item_id=ANY(%s)
             AND a.ativo AND i.criada_em>=a.vinculado_em""",
        (*scope, conversa, items)).fetchall()


def _evidence(row, identity):
    if (not row or row[3] is None or row[6] is None or row[16] not in ("entrada", "saida_externa")
            or row[18] not in ("imagem", "audio") or row[19] != "indisponivel"):
        return None
    e = lab.Evidence(identity, row[14], row[15], row[16] == "saida_externa", row[17],
                     "imageMessage" if row[18] == "imagem" else "audioMessage", row[5], row[4], bytes(row[3]))
    age = row[20].timestamp() - e.timestamp
    if not queue._valid_evidence(e) or not MIN_AGE <= age <= MAX_AGE or not row[8] > row[20]:
        return None
    return e if hmac.compare_digest(_binding(e), bytes(row[6])) else None


def estados(env, conversa, messages):
    """Only safe label/nonce, never proof or provider metadata in SSR/poll."""
    if runtime_company() != env.company_id or not _table(env):
        return
    cid, aid, identity = _operator_scope(env)
    ids = [UUID(m["id"]) for m in messages if m["midia"] and m["midia"]["estado"] in ("indisponivel", "disponivel")]
    rows = {str(r[0]): r for r in _rows(env, (cid, aid), conversa, ids)} if ids else {}
    for m in messages:
        midia = m["midia"]
        if not midia:
            continue
        row = rows.get(m["id"])
        if midia["estado"] == "disponivel":
            if row and row[1] == "recuperado":
                midia["recuperacao"] = {"estado": "recuperado"}
            continue
        if midia["estado"] != "indisponivel":
            continue
        status = {"estado": "sem_prova"}
        if row and row[1] in ("pendente", "reservado"):
            status = {"estado": "verificando" if row[8] > row[20] and
                      (row[1] == "pendente" or row[12] > row[20]) else "recusado"}
        elif row and row[1] == "recusado":
            status = {"estado": "recusado"}
        elif row and row[1] == "evidencia":
            if _evidence(row, identity):
                status = {"estado": "elegivel", "nonce": str(row[2])}
            elif row[8] > row[20] and row[20].timestamp() - row[17] < MIN_AGE:
                status = {"estado": "aguardar"}
        midia["recuperacao"] = status


def solicitar(env, conversa, item, nonce, *, confirmar):
    """The only transition that allows external retrieval. No network in this transaction."""
    if confirmar is not True or not all(isinstance(x, UUID) for x in (conversa, item, nonce)):
        raise chat.ChatErro("Confirme a mídia selecionada.")
    cid, aid, identity = _operator_scope(env, lock=True)
    rows = _rows(env, (cid, aid), conversa, [item])
    row = rows[0] if len(rows) == 1 else None
    if not row or row[1] != "evidencia" or row[2] != nonce or not _evidence(row, identity):
        raise chat.ChatErro("Não foi possível validar a mídia selecionada. Atualize a conversa.")
    active = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s
           AND estado IN ('pendente','reservado') AND expira_em>clock_timestamp()
           AND (estado='pendente' OR lease_ate>clock_timestamp())""", (cid, aid)).fetchone()[0]
    issued = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s
           AND solicitado_em>clock_timestamp()-interval '1 hour'""", (cid, aid)).fetchone()[0]
    if active or issued >= MAX_REQUESTS_HOUR:
        raise chat.ChatErro("Há uma recuperação em andamento ou o limite foi atingido. Aguarde.")
    changed = env.conn.execute(
        """UPDATE wa_evo_media_selected SET estado='pendente',solicitado_por=%s,solicitado_em=clock_timestamp()
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND item_id=%s AND nonce=%s
             AND estado='evidencia' AND expira_em>clock_timestamp()""",
        (env.user_id, cid, aid, conversa, item, nonce)).rowcount
    if changed != 1:
        raise chat.ChatErro("Mídia indisponível. Atualize a conversa.")
    return "pendente"


def _terminal(env, scope, item, state):
    env.conn.execute(
        """UPDATE wa_evo_media_selected SET estado=%s,finalizado_em=clock_timestamp(),sha256=NULL,
           tamanho=NULL,mime=NULL,vinculo_sha256=NULL,lease_ate=NULL,token=NULL
           WHERE company_id=%s AND conta_id=%s AND item_id=%s AND estado IN ('pendente','reservado')""",
        (state, *scope, item))


def limpar(env, identity):
    # Retention stays active with the existing automatic worker even if the
    # selected flag is switched off. This path never claims work or uses the network.
    if queue.runtime_company() != env.company_id or not _table(env):
        return
    scope = queue._scope(env, identity)
    if not scope:
        return
    _set_scope(env, scope[0])
    disabled = runtime_company() != env.company_id
    # Keep audit for requested attempts. Unrequested proof removed on expiry,
    # feature disable or if replay/automatic recovery already stored valid media.
    env.conn.execute(
        """DELETE FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s AND item_id IN (
           SELECT j.item_id FROM wa_evo_media_selected j JOIN wa_evo_media m ON
            (m.company_id,m.conta_id,m.conversa_id,m.item_id)=(j.company_id,j.conta_id,j.conversa_id,j.item_id)
           WHERE j.company_id=%s AND j.conta_id=%s AND j.estado='evidencia'
             AND (%s OR j.expira_em<=clock_timestamp() OR m.estado='disponivel')
           ORDER BY j.expira_em LIMIT 50)""", (*scope, *scope, disabled))
    expired = env.conn.execute(
        """SELECT item_id FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s
          AND estado IN ('pendente','reservado')
          AND (%s OR estado='pendente' AND expira_em<=clock_timestamp()
            OR estado='reservado' AND lease_ate<=clock_timestamp())
          ORDER BY expira_em LIMIT 50""", (*scope, disabled)).fetchall()
    for item, in expired:
        _terminal(env, scope, item, "recusado")


def auto_guard(env, scope):
    """Existing automatic claim lock also fences the manual worker, no extra I/O."""
    if runtime_company() != scope[0] or not _table(env):
        return False, 0
    _set_scope(env, scope[0])
    active, recent = env.conn.execute(
        """SELECT count(*) FILTER (WHERE estado='reservado' AND lease_ate>clock_timestamp()),
                  count(*) FILTER (WHERE reservado_em>clock_timestamp()-interval '1 minute')
           FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s""", scope).fetchone()
    return bool(active), recent


def reservar_proximo(env, identity):
    scope = _worker_scope(env, identity)
    if not scope:
        return None
    active, recent = auto_guard(env, scope)
    auto_active, auto_recent = env.conn.execute(
        """SELECT count(*) FILTER (WHERE estado='reservado' AND lease_ate>clock_timestamp()),
                  count(*) FILTER (WHERE reservado_em>clock_timestamp()-interval '1 minute')
           FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s""", scope).fetchone()
    if active or recent or auto_active or auto_recent >= queue.MAX_CLAIMS_PER_MINUTE:
        return None
    pending = env.conn.execute(
        """SELECT conversa_id,item_id FROM wa_evo_media_selected WHERE company_id=%s AND conta_id=%s
           AND estado='pendente' AND expira_em>clock_timestamp()
           ORDER BY solicitado_em,item_id LIMIT 1""", scope).fetchone()
    if not pending:
        return None
    conversa, item = pending
    rows = _rows(env, scope, conversa, [item])
    row = rows[0] if len(rows) == 1 else None
    e = _evidence(row, identity)
    if not e or not _admin_atual(env, row[9]):
        _terminal(env, scope, item, "recusado")
        return None
    token = uuid4()
    changed = env.conn.execute(
        """UPDATE wa_evo_media_selected SET estado='reservado',token=%s,reservado_em=clock_timestamp(),
           lease_ate=least(expira_em,clock_timestamp()+interval '90 seconds')
           WHERE company_id=%s AND conta_id=%s AND item_id=%s AND estado='pendente'
             AND expira_em>clock_timestamp()+interval '1 second'""", (token, *scope, item)).rowcount
    return queue.Ticket(*scope, conversa, item, token, e) if changed == 1 else None


def _matching(env, ticket):
    if not isinstance(ticket, queue.Ticket):
        return None
    scope = _worker_scope(env, ticket.evidence.account)
    if scope != (ticket.company_id, ticket.account_id):
        return None
    rows = _rows(env, scope, ticket.conversation_id, [ticket.item_id])
    row = rows[0] if len(rows) == 1 else None
    if (not row or row[1] != "reservado" or row[13] != ticket.token or row[12] <= row[20]
            or not _admin_atual(env, row[9]) or _evidence(row, ticket.evidence.account) != ticket.evidence):
        return None
    return scope


def vinculo_valido(env, ticket):
    return _matching(env, ticket) is not None


def concluir(env, ticket, result):
    scope = _matching(env, ticket)
    if not scope:
        return False
    e = ticket.evidence
    kind = media.TYPES[e.kind][0]
    stored = False
    if (isinstance(result, media.Midia) and result.estado == "disponivel" and result.tipo == kind
            and result.mime == e.mime and isinstance(result.dados, bytes) and len(result.dados) == e.length
            and hmac.compare_digest(hashlib.sha256(result.dados).digest(), e.sha256)
            and (media._imagem(e.mime, result.dados) if kind == "imagem" else media._audio(e.mime, result.dados))):
        chat._gravar_midia(env, ticket.account_id, ticket.conversation_id, ticket.item_id, result)
        stored = bool(env.conn.execute(
            """SELECT 1 FROM wa_evo_media WHERE (company_id,conta_id,conversa_id,item_id)=(%s,%s,%s,%s)
               AND estado='disponivel'""", (*scope, ticket.conversation_id, ticket.item_id)).fetchone())
    _terminal(env, scope, ticket.item_id, "recuperado" if stored else "recusado")
    return stored
