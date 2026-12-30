"""Authenticated, opt-in Evolution 2.3.8 receipt metadata (no synthetic receipts).

Source: upstream whatsapp.baileys.service.ts tag 2.3.8, messages.update:
flat keyId/remoteJid/fromMe/status/instanceId; no remoteJidAlt or receipt timestamp.
SERVER_ACK has an upstream fallback and is NOT proof of delivery.
"""
from __future__ import annotations

import os

from . import evolution_chat_transport as provider

ESTADOS = {"DELIVERY_ACK": 1, "READ": 2}
ROTULOS = {1: "entregue", 2: "lida"}


def habilitado():
    return os.getenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS") == "1"


def interpretar(data, provider_id):
    if (not isinstance(data, dict) or data.get("instanceId") != provider_id
            or data.get("fromMe") is not True
            or data.get("participant") not in (None, "")
            or data.get("remoteJidAlt") not in (None, "")
            or data.get("message") is not None or data.get("pollUpdates") is not None):
        return None
    mid = data.get("keyId")
    if not isinstance(mid, str) or not provider.MSG_ID.fullmatch(mid):
        return None
    # Upstream does not carry remoteJidAlt in updates. Reject LID and non-PN
    # instead of inferring phone from prior messages or expanding the contract.
    numero = provider.numero_entrada({"remoteJid": data.get("remoteJid")})
    status = data.get("status")
    rank = ESTADOS.get(status) if isinstance(status, str) else None
    return (mid, numero, rank) if numero and rank else None


def gravar(env, account_id, provider_id, data):
    if not habilitado():
        return False
    parsed = interpretar(data, provider_id)
    if not parsed:
        return False
    mid, numero, rank = parsed
    cid = env.company_id
    # No message is created and no dispatch is resolved here. Outgoing echo and
    # native ACK can coexist, but they must refer to the very same conversation.
    # Never match by time/body/aliases, or a different direction or account.
    rows = env.conn.execute(
        """SELECT DISTINCT c.id,c.contato FROM wa_evo_item i JOIN wa_evo_conversa c
           ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
           WHERE i.company_id=%s AND i.conta_id=%s AND (i.id_externo=%s OR (i.midia_fonte='provider' AND i.midia_ack_id=%s))
             AND (i.direcao='saida_externa' OR (i.direcao='saida' AND (i.envio_estado='aceito'
               OR (i.midia_fonte='provider' AND i.midia_ack_id IS NOT NULL))))""",
        (cid, account_id, mid, mid)).fetchall()
    if len(rows) != 1 or rows[0][1] != numero:
        return False
    env.conn.execute(
        """INSERT INTO wa_evo_recibo(company_id,conta_id,conversa_id,id_externo,nivel)
           VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT(company_id,conta_id,conversa_id,id_externo)
           DO UPDATE SET nivel=excluded.nivel WHERE wa_evo_recibo.nivel<excluded.nivel""",
        (cid, account_id, rows[0][0], mid, rank))
    return True
