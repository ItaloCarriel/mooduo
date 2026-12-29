"""Durable single-item reservation and fencing, opt-in for the pinned pilot.

Laboratory mode is restricted to synthetic databases. Runtime mode requires a
separate explicit flag, existing chat/media flags and exact company identity.
The caller commits reservation before I/O; no provider calls occur here.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from uuid import UUID, uuid4

from . import evolution_chat as chat
from . import evolution_chat_media as media
from . import evolution_chat_media_recovery_lab as lab
from . import evolution_chat_transport as provider

MAX_PENDING = 8
MAX_CLAIMS_PER_MINUTE = 2
RUNTIME_FLAG = "MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY"


def runtime_company():
    if os.getenv(RUNTIME_FLAG) != "1" or not media.habilitado():
        return None
    try:
        value = os.getenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", "")
        company = UUID(value)
        return company if str(company) == value else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True, repr=False)
class Ticket:
    company_id: UUID
    account_id: UUID
    conversation_id: UUID
    item_id: UUID
    token: UUID
    evidence: lab.Evidence


def _scope(env, identity):
    if (not media.habilitado() or env.user_id is not None or not env.company_id or tuple(env.company_ids) != (env.company_id,)
            or not isinstance(identity, provider.Identidade)):
        return None
    if runtime_company() != env.company_id:
        # A laboratory flag alone never enables the real database.
        if os.getenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB") != "1":
            return None
        dbname = env.conn.execute("SELECT current_database()").fetchone()[0]
        if not dbname.startswith("mooduo_test"):
            return None
    chat._config(env)
    account = chat._conta(env, lock=True)
    if not account or account[1:4] != (identity.conta_ref, identity.owner_ref, identity.instancia):
        return None
    scoped = env.conn.execute(
        """SELECT 1 FROM wa_evo_conta WHERE company_id=%s AND id=%s AND ativo
           AND provider_id=%s AND origin=%s""",
        (env.company_id, account[0], identity.provider_id, identity.origin)).fetchone()
    if not scoped:
        return None
    env.conn.execute("SELECT set_config('mooduo.evo_recuperacao_empresa',%s,true)", (str(env.company_id),))
    return env.company_id, account[0]


def _valid_evidence(evidence):
    return (isinstance(evidence, lab.Evidence) and isinstance(evidence.kind, str) and evidence.kind in lab.MIMES
            and type(evidence.timestamp) is int and evidence.timestamp > 0
            and isinstance(evidence.message_id, str) and provider.MSG_ID.fullmatch(evidence.message_id)
            and isinstance(evidence.number, str) and provider.JID.fullmatch(evidence.number + "@s.whatsapp.net")
            and type(evidence.from_me) is bool and isinstance(evidence.sha256, bytes) and len(evidence.sha256) == 32
            and isinstance(evidence.mime, str) and evidence.mime in lab.MIMES[evidence.kind]
            and type(evidence.length) is int and 0 < evidence.length <= media.MAX_BYTES)


def reservar_evento(env, conversa, item, evidence) -> bool:
    """Queue one authenticated fresh event; deny replay, other accounts and old media."""
    if not _valid_evidence(evidence) or not isinstance(conversa, UUID) or not isinstance(item, UUID):
        return False
    scope = _scope(env, evidence.account)
    if not scope:
        return False
    cid, aid = scope
    count = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s
           AND estado IN ('pendente','reservado') AND expira_em>clock_timestamp()""", (cid, aid)).fetchone()[0]
    if count >= MAX_PENDING:
        return False
    # Bound both pending queue and rows created during the freshness window.
    issued = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s
           AND criado_em>clock_timestamp()-interval '15 minutes'""", (cid, aid)).fetchone()[0]
    if issued >= MAX_PENDING * 2:
        return False
    kind = media.TYPES[evidence.kind][0]
    direction = "saida_externa" if evidence.from_me else "entrada"
    row = env.conn.execute(
        """WITH stamp AS (SELECT clock_timestamp() AS ts)
           INSERT INTO wa_evo_media_recovery_job
             (item_id,company_id,conta_id,conversa_id,sha256,tamanho,mime,criado_em,expira_em)
           SELECT i.id,i.company_id,i.conta_id,i.conversa_id,%s,%s,%s,stamp.ts,
                  i.criada_em+interval '15 minutes'
           FROM wa_evo_item i JOIN wa_evo_conversa c
             ON (c.company_id,c.conta_id,c.id)=(i.company_id,i.conta_id,i.conversa_id)
           JOIN wa_evo_media m ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=
                                  (i.company_id,i.conta_id,i.conversa_id,i.id)
           CROSS JOIN stamp
           WHERE (i.company_id,i.conta_id,i.conversa_id,i.id)=(%s,%s,%s,%s)
             AND i.direcao=%s AND i.id_externo=%s AND c.contato=%s AND i.criada_em=to_timestamp(%s)
             AND i.criada_em<=stamp.ts AND i.criada_em+interval '15 minutes'>stamp.ts
             AND i.criada_em>=(SELECT a.vinculado_em FROM wa_evo_conta a
                              WHERE a.company_id=i.company_id AND a.id=i.conta_id AND a.ativo)
             AND m.estado='indisponivel' AND m.tipo=%s
           ON CONFLICT(item_id) DO NOTHING RETURNING item_id""",
        (evidence.sha256,evidence.length,evidence.mime,cid,aid,conversa,item,direction,
         evidence.message_id,evidence.number,evidence.timestamp,kind)).fetchone()
    return row is not None


def reservar_proximo(env, identity) -> Ticket | None:
    """Claim at most one new job per account; lease expiration never permits retry."""
    scope = _scope(env, identity)
    if not scope:
        return None
    cid, aid = scope
    if env.conn.execute(
        """SELECT 1 FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s
           AND estado='reservado' AND lease_ate>clock_timestamp() LIMIT 1""", (cid, aid)).fetchone():
        return None
    claims = env.conn.execute(
        """SELECT count(*) FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s
           AND reservado_em>clock_timestamp()-interval '1 minute'""", (cid, aid)).fetchone()[0]
    # A selected manual job shares the same account lock and total claim budget.
    from . import evolution_chat_media_selected as selected

    active_selected, selected_claims = selected.auto_guard(env, scope)
    if active_selected or claims + selected_claims >= MAX_CLAIMS_PER_MINUTE:
        return None
    token = uuid4()
    row = env.conn.execute(
        """WITH stamp AS (SELECT clock_timestamp() AS ts),
           eligible AS (
             SELECT j.item_id,i.id_externo,c.contato,i.direcao,extract(epoch from i.criada_em)::bigint AS stamp_epoch,m.tipo
             FROM wa_evo_media_recovery_job j JOIN wa_evo_item i
               ON (j.company_id,j.conta_id,j.conversa_id,j.item_id)=(i.company_id,i.conta_id,i.conversa_id,i.id)
             JOIN wa_evo_conversa c ON (c.company_id,c.conta_id,c.id)=(i.company_id,i.conta_id,i.conversa_id)
             JOIN wa_evo_media m ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=
                                    (i.company_id,i.conta_id,i.conversa_id,i.id)
             CROSS JOIN stamp
             WHERE j.company_id=%s AND j.conta_id=%s AND j.estado='pendente' AND j.expira_em>stamp.ts
               AND i.id_externo IS NOT NULL AND i.direcao IN ('entrada','saida_externa')
               AND m.estado='indisponivel'
             ORDER BY j.criado_em,j.item_id LIMIT 1
           )
           UPDATE wa_evo_media_recovery_job j
              SET estado='reservado',token=%s,reservado_em=stamp.ts,
                  lease_ate=least(j.expira_em,stamp.ts+interval '90 seconds')
           FROM eligible e,stamp
           WHERE j.item_id=e.item_id AND j.company_id=%s AND j.conta_id=%s AND j.estado='pendente'
           RETURNING j.item_id,j.conversa_id,j.sha256,j.tamanho,j.mime,e.id_externo,e.contato,e.direcao,
                     e.stamp_epoch,e.tipo""",
        (cid,aid,token,cid,aid)).fetchone()
    if not row:
        return None
    item,conversa,digest,length,mime,mid,pn,dir_,timestamp,kind = row
    evidence = lab.Evidence(identity,mid,pn,dir_=="saida_externa",timestamp,
                            "imageMessage" if kind=="imagem" else "audioMessage",mime,length,bytes(digest))
    if not _valid_evidence(evidence):
        return None
    return Ticket(cid,aid,conversa,item,token,evidence)


def _matching_job(env, ticket, scope):
    if (ticket.company_id,ticket.account_id) != scope:
        return False
    e=ticket.evidence
    row=env.conn.execute(
        """SELECT 1 FROM wa_evo_media_recovery_job j
           JOIN wa_evo_item i ON (j.company_id,j.conta_id,j.conversa_id,j.item_id)=
                                 (i.company_id,i.conta_id,i.conversa_id,i.id)
           JOIN wa_evo_conversa c ON (c.company_id,c.conta_id,c.id)=(i.company_id,i.conta_id,i.conversa_id)
           JOIN wa_evo_media m ON (m.company_id,m.conta_id,m.conversa_id,m.item_id)=
                                  (i.company_id,i.conta_id,i.conversa_id,i.id)
           WHERE (j.company_id,j.conta_id,j.conversa_id,j.item_id)=(%s,%s,%s,%s)
             AND j.estado='reservado' AND j.token=%s AND j.lease_ate>clock_timestamp()
             AND j.sha256=%s AND j.tamanho=%s AND j.mime=%s AND i.id_externo=%s
             AND i.criada_em=to_timestamp(%s) AND i.direcao=%s AND c.contato=%s
             AND m.estado='indisponivel' AND m.tipo=%s""",
        (*scope,ticket.conversation_id,ticket.item_id,ticket.token,e.sha256,e.length,e.mime,
         e.message_id,e.timestamp,"saida_externa" if e.from_me else "entrada",e.number,
         media.TYPES[e.kind][0])).fetchone()
    return row is not None


def vinculo_valido(env, ticket) -> bool:
    """Recheck before and after external I/O in fresh short transactions."""
    if not isinstance(ticket, Ticket) or not _valid_evidence(ticket.evidence):
        return False
    scope=_scope(env,ticket.evidence.account)
    return bool(scope and _matching_job(env,ticket,scope))


def concluir(env, ticket, result) -> bool:
    """Store only exact verified bytes atomically under the account lock; never overwrite."""
    if not isinstance(ticket, Ticket) or not _valid_evidence(ticket.evidence):
        return False
    scope=_scope(env,ticket.evidence.account)
    if not scope or not _matching_job(env,ticket,scope):
        return False
    e=ticket.evidence
    kind=media.TYPES[e.kind][0]
    stored=False
    if (isinstance(result, media.Midia) and result.estado=="disponivel" and result.tipo==kind
            and result.mime==e.mime and isinstance(result.dados,bytes) and len(result.dados)==e.length
            and hmac.compare_digest(hashlib.sha256(result.dados).digest(),e.sha256)
            and (media._imagem(e.mime,result.dados) if kind=="imagem" else media._audio(e.mime,result.dados))):
        chat._gravar_midia(env,ticket.account_id,ticket.conversation_id,ticket.item_id,result)
        stored=bool(env.conn.execute(
            "SELECT 1 FROM wa_evo_media WHERE company_id=%s AND conta_id=%s AND item_id=%s AND estado='disponivel'",
            (*scope,ticket.item_id)).fetchone())
    env.conn.execute(
        """UPDATE wa_evo_media_recovery_job SET estado='encerrado',token=NULL,lease_ate=NULL,
             sha256=NULL,tamanho=NULL,mime=NULL
           WHERE company_id=%s AND conta_id=%s AND item_id=%s AND token=%s AND estado='reservado'""",
        (*scope,ticket.item_id,ticket.token))
    return stored


def limpar_expirados(env, identity):
    """Bounded expiration. New enqueue rejects stale ledger timestamp even after cleanup."""
    scope=_scope(env,identity)
    if not scope:
        return 0
    return env.conn.execute(
        """DELETE FROM wa_evo_media_recovery_job WHERE company_id=%s AND conta_id=%s
           AND item_id IN (SELECT item_id FROM wa_evo_media_recovery_job
               WHERE company_id=%s AND conta_id=%s AND expira_em<=clock_timestamp()-interval '1 minute'
                 AND criado_em<=clock_timestamp()-interval '15 minutes'
               ORDER BY expira_em LIMIT 50)""",(*scope,*scope)).rowcount
