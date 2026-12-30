"""Test-only typed outbox. No network, credential, route, runtime or migration."""
from __future__ import annotations

import os
from uuid import UUID, uuid4

from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from tests._banco_teste import e_banco_de_teste

QUOTA = M.MAX_ACCOUNT


def escopo(env):
    if os.environ.get("MOODUO_TEST_EVOLUTION_OUTBOX_LAB") != "1":
        raise M.AnexoErro("Laboratório desativado.")
    dbname, role = env.conn.execute("SELECT current_database(),current_user").fetchone()
    if not e_banco_de_teste(dbname) or role != os.environ.get("MOODUO_TEST_DB_USER"):
        raise M.AnexoErro("Banco de laboratório não confirmado.")
    C._admin(env)
    if not env.company_id or env.company_id not in env.company_ids:
        raise M.AnexoErro("Empresa não confirmada.")
    env.conn.execute("SELECT set_config('mooduo.outbox_lab_empresa',%s,true)", (str(env.company_id),))


def conta_conversa(env, aid, cv):
    escopo(env)
    cid = env.company_id
    conta = env.conn.execute(
        "SELECT conta_ref FROM wa_evo_outbox_lab.conta WHERE company_id=%s AND id=%s FOR UPDATE",
        (cid, aid)).fetchone()
    conversa = env.conn.execute(
        """SELECT destino,consentido FROM wa_evo_outbox_lab.conversa WHERE company_id=%s
           AND conta_id=%s AND id=%s FOR UPDATE""", (cid, aid, cv)).fetchone()
    if not conta or not conversa:
        raise M.AnexoErro("Conta/conversa não confirmada.")
    return conta[0], conversa


def reservar(env, aid, cv, nonce, *, anexo=None, texto=None, confirmar=False):
    """Both types share one nonce and lock, in a synthetic outbox only."""
    _ref, (destino, consentido) = conta_conversa(env, aid, cv)
    if not isinstance(nonce, UUID) or (anexo is None) == (texto is None):
        raise M.AnexoErro("Tentativa inválida.")
    if anexo is not None:
        if not isinstance(anexo, M.Anexo) or confirmar is not True:
            raise M.AnexoErro("Confirme a seleção de anexo.")
        spec = (anexo.tipo, None, anexo.origem, anexo.mime, anexo.nome, anexo.dados, anexo.sha256)
    else:
        if not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 4096 or chr(0) in texto:
            raise M.AnexoErro("Texto inválido.")
        spec = ("texto", texto.strip(), None, None, None, None, None)
    cid, uid = env.company_id, env.user_id
    prev = env.conn.execute(
        """SELECT id,conversa_id,autor,tipo,corpo,origem,mime,nome,dados,sha256,estado
           FROM wa_evo_outbox_lab.item WHERE company_id=%s AND conta_id=%s AND nonce=%s""",
        (cid, aid, nonce)).fetchone()
    if prev:
        if prev[1:10] != (cv, uid, *spec):
            raise M.AnexoErro("Nonce já reservado para outra mensagem.")
        return prev[0], prev[10]
    if env.conn.execute(
        """SELECT 1 FROM wa_evo_outbox_lab.item WHERE company_id=%s AND conta_id=%s AND conversa_id=%s
           AND estado='incerto' LIMIT 1""", (cid, aid, cv)).fetchone():
        raise M.AnexoErro("Há tentativa incerta; não reenvie.")
    if not consentido and confirmar is not True:
        raise M.AnexoErro("Confirme a autorização de primeiro contato.")
    if anexo:
        usado = env.conn.execute(
            """SELECT coalesce(sum(octet_length(dados)),0) FROM wa_evo_outbox_lab.item
               WHERE company_id=%s AND conta_id=%s""", (cid, aid)).fetchone()[0]
        if usado + len(anexo.dados) > QUOTA or len(anexo.dados) > M.MAX_BYTES:
            raise M.AnexoErro("Limite de armazenamento de anexos atingido.")
    env.conn.execute(
        "UPDATE wa_evo_outbox_lab.conversa SET consentido=true WHERE company_id=%s AND conta_id=%s AND id=%s",
        (cid, aid, cv))
    rid = uuid4()
    env.conn.execute(
        """INSERT INTO wa_evo_outbox_lab.item
           (company_id,conta_id,conversa_id,id,destino,autor,nonce,tipo,corpo,origem,mime,nome,dados,sha256)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (cid, aid, cv, rid, destino, uid, nonce, *spec))
    return rid, "incerto"


def claim(env, aid, cv, rid):
    ref, (_dest, consentido) = conta_conversa(env, aid, cv)
    if not consentido:
        raise M.AnexoErro("Consentimento não confirmado.")
    token = uuid4()
    row = env.conn.execute(
        """UPDATE wa_evo_outbox_lab.item SET token=%s,disparada_em=clock_timestamp()
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s
           AND estado='incerto' AND token IS NULL AND tipo<>'texto'
           RETURNING nonce,destino,tipo,origem,mime,nome,dados,sha256""",
        (token, env.company_id, aid, cv, rid, env.user_id)).fetchone()
    if not row:
        return None
    nonce, dest, tipo, origem, mime, nome, dados, sha = row
    r = M.ReservaAnexo(env.company_id, aid, cv, rid, nonce, env.user_id, ref, dest, sha, tipo, origem)
    a = M.Anexo(tipo, origem, mime, nome, bytes(dados), sha)
    return token, r, a


def finalizar(env, aid, cv, rid, token, ack=None):
    """Synthetic ACK only; unknown response remains incerto and never unlocks."""
    ref, (_dest, _confirmado) = conta_conversa(env, aid, cv)
    row = env.conn.execute(
        """SELECT nonce,destino,tipo,origem,sha256 FROM wa_evo_outbox_lab.item
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s
           AND token=%s AND estado='incerto' AND terminal_em IS NULL FOR UPDATE""",
        (env.company_id, aid, cv, rid, env.user_id, token)).fetchone()
    if not row:
        raise M.AnexoErro("Tentativa não confirmada.")
    nonce, dest, tipo, origem, sha = row
    reserva = M.ReservaAnexo(env.company_id, aid, cv, rid, nonce, env.user_id, ref, dest, sha, tipo, origem)
    try:
        mid = M.confirmar_ack(reserva, ack)
    except M.AnexoErro:
        mid = None
    return env.conn.execute(
        """UPDATE wa_evo_outbox_lab.item SET terminal_em=clock_timestamp(),estado=%s,id_externo=%s
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s AND token=%s
           AND estado='incerto' AND terminal_em IS NULL RETURNING estado""",
        ("aceito" if mid else "incerto", mid, env.company_id, aid, cv, rid, env.user_id, token)).fetchone()[0]


def cancelar(env, aid, cv, rid, *, confirmar):
    conta_conversa(env, aid, cv)
    if confirmar is not True:
        raise M.AnexoErro("Confirme o cancelamento.")
    row = env.conn.execute(
        """UPDATE wa_evo_outbox_lab.item SET estado='nao_enviado'
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s
           AND estado='incerto' AND token IS NULL AND disparada_em IS NULL
           RETURNING id""", (env.company_id, aid, cv, rid, env.user_id)).fetchone()
    if not row:
        raise M.AnexoErro("Tentativa disparada ou já encerrada; não reenvie.")
    return row[0]
