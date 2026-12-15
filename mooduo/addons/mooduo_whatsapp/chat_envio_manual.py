"""Manual reply, separate from routing and simulations. Disabled unless explicitly enabled."""
from __future__ import annotations

import os
from uuid import UUID

from mooduo import clock
from mooduo.uuid7 import uuid7

from . import chat_ponte as WA
from . import cloud_api as CA
from . import credenciais as CR
from .envio_wa import telefone_proprio

INCERTO = "Uma tentativa ainda precisa de conferência. Não envie outra mensagem nesta conversa."
INDISPONIVEL = "O envio real do Chat não está disponível."
FALHA = "A resposta não foi enviada."


def habilitado() -> bool:
    return CA.eh_central() and CA.envio_real() and os.getenv("MOODUO_WA_CHAT_ENVIO_REAL") == "1"


def reservar(env, ctx, conversa: UUID, chave: UUID, corpo: str):
    """Reserve transactionally. Caller must commit before invoking despachar()."""
    if not habilitado():
        return None, INDISPONIVEL
    ficha = WA.ficha(env, ctx, conversa)
    if not ficha:
        return None, "Conversa indisponível."
    if not corpo.strip() or len(corpo) > 4096:
        return None, "Informe uma resposta de até 4096 caracteres."
    cid = env.company_id
    # Serialize reservations for this conversation, including attempts with different nonces.
    env.conn.execute(
        "SELECT 1 FROM wa_chat_conversa WHERE company_id=%s AND id=%s FOR UPDATE", (cid, conversa),
    ).fetchone()
    previa = env.conn.execute(
        "SELECT envio_estado FROM wa_chat_item WHERE company_id=%s AND conversa_id=%s AND direcao='saida' AND chave=%s",
        (cid, conversa, str(chave)),
    ).fetchone()
    if previa:
        return None, INCERTO if previa[0] == "incerto" else None
    if env.conn.execute(
        "SELECT 1 FROM wa_chat_item WHERE company_id=%s AND conversa_id=%s AND envio_estado='incerto' LIMIT 1",
        (cid, conversa),
    ).fetchone():
        return None, INCERTO
    problema = WA.erro_resposta(env, ficha)
    if problema:
        return None, problema
    rid = uuid7()
    env.conn.execute(
        """INSERT INTO wa_chat_item (id,company_id,conversa_id,direcao,chave,corpo,autor,criada_em,envio_estado)
           VALUES (%s,%s,%s,'saida',%s,%s,%s,%s,'incerto')""",
        (rid, cid, conversa, str(chave), corpo.strip(), env.user_id, clock.now()),
    )
    return rid, None


def _encerrar(env, rid, estado, mensagem_externa_id=None):
    env.conn.execute(
        """UPDATE wa_chat_item SET envio_estado=%s,mensagem_externa_id=%s
             WHERE company_id=%s AND id=%s AND envio_estado='incerto' AND disparada_em IS NOT NULL""",
        (estado, mensagem_externa_id, env.company_id, rid),
    )


def despachar(env, ctx, conversa: UUID, rid: UUID):
    """Exactly one in-process dispatcher may take a reservation; never retry an uncertain call.

    The committed reservation is permanently uncertain until proven accepted/rejected. Row
    locking plus the in-db claim prevents duplicate invocations in normal concurrency. The caller
    does not expose this function as a route; once a process dies, no retry job takes reservations.
    """
    ficha = WA.ficha(env, ctx, conversa)
    if not ficha:
        return "Conversa indisponível."
    cid, telefone = env.company_id, ficha["phone_number_id"]
    tentativa = env.conn.execute(
        """UPDATE wa_chat_item SET disparada_em=now()
             WHERE company_id=%s AND id=%s AND conversa_id=%s AND autor=%s
               AND direcao='saida' AND envio_estado='incerto' AND disparada_em IS NULL RETURNING corpo""",
        (cid, rid, conversa, env.user_id),
    ).fetchone()
    if not tentativa:
        return INCERTO
    if not habilitado():
        _encerrar(env, rid, "nao_enviado")
        return INDISPONIVEL
    problema = WA.erro_resposta(env, ficha)
    credencial = env.conn.execute(
        """SELECT 1 FROM wa_credencial WHERE company_id=%s AND phone_number_id=%s
           AND coalesce(token_enc,'')<>'' FOR SHARE""", (cid, telefone),
    ).fetchone()
    if problema or telefone_proprio(env) != telefone or not credencial:
        _encerrar(env, rid, "nao_enviado")
        return problema or "A credencial do número da conversa não está configurada."
    token = CR.token(env)
    if not token:
        _encerrar(env, rid, "nao_enviado")
        return "A credencial do número da conversa está indisponível."
    try:
        payload = CA.montar_texto(ficha["contato"], tentativa[0])
        res = CA.chamar(telefone, token, payload)
    except CA.WhatsAppErro as exc:
        if exc.permanente:
            _encerrar(env, rid, "recusado")
            return FALHA
        return INCERTO
    except Exception:  # noqa: BLE001 - Never return client credentials or repeat an uncertain call.
        return INCERTO
    if res.get("simulado"):
        _encerrar(env, rid, "nao_enviado")
        return INDISPONIVEL
    if not res.get("id"):
        return INCERTO
    _encerrar(env, rid, "aceito", res["id"])
    return None

