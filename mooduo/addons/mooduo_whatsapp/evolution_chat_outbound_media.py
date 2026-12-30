"""Explicit user-selected media dispatch. Disabled unless deployment and exact DB account authorize.
The legacy text fields remain forbidden. No bulk, queue, automatic retry or source URL.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import UUID, uuid4

from . import cloud_api
from . import evolution_chat as C
from . import evolution_chat_outbound_media_lab as M
from . import evolution_chat_transport as T


def habilitado():
    return os.getenv("MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA") == "1"


def _escopo(env):
    C._admin(env)
    if not habilitado():
        raise M.AnexoErro("Envio de anexos ainda não está habilitado.")
    env.conn.execute("SELECT set_config('mooduo.evo_saida_empresa',%s,true)", (str(env.company_id),))
    env.conn.execute("SELECT set_config('mooduo.evo_midia_real','1',true)")


def _liberada(env, acc):
    # Deployment must explicitly review isolated provider storage, webhooks,
    # S3/Chatwoot and external replication, then authorize this exact account.
    if not acc or not env.conn.execute(
            "SELECT wa_evo_midia_real_liberada(%s,%s)", (env.company_id, acc[0])).fetchone()[0]:
        raise M.AnexoErro("Envio de anexos não autorizado nesta conta.")


def disponivel(env):
    try:
        _escopo(env)
        C._config(env)
        _liberada(env, C._conta(env))
        return cloud_api.envio_real()
    except (C.ChatErro, M.AnexoErro):
        return False


def reservar(env, conversa, nonce, dados, mime, nome, origem, identidade, *, confirmar, consentimento):
    """Only the active explicitly authorized account may enter; reserve and attach share one transaction."""
    _escopo(env)
    url, _key, inst = C._config(env)
    if not cloud_api.envio_real() or not isinstance(nonce, UUID):
        raise M.AnexoErro("Reserva indisponível.")
    anexo = M.preparar(dados, mime, nome, origem, confirmado=confirmar)
    account = C._conta(env, lock=True)
    cv = C._conversa(env, conversa, account[0], lock=True) if account else None
    if (not cv or not isinstance(identidade, T.Identidade) or identidade.conta_ref != account[1]
            or identidade.owner_ref != account[2] or identidade.instancia != inst
            or identidade.origin != T.origin(url) or (cv[1] and not C._vinculo_valido(env, cv[1], cv[0]))):
        raise M.AnexoErro("Identidade da reserva não confirmada.")
    cid, aid, uid = env.company_id, account[0], env.user_id
    _liberada(env, account)
    etiqueta = {"imagem": "Imagem", "audio": "Áudio", "documento": "Documento"}[anexo.tipo]
    prev = env.conn.execute(
        """SELECT i.id,i.conversa_id,i.autor,i.tipo_saida,i.corpo,i.envio_estado,
                  a.origem,a.mime,a.nome,a.sha256,a.destino,a.conta_ref,a.dados,i.midia_fonte,i.midia_ack_id
           FROM wa_evo_item i LEFT JOIN wa_evo_saida_anexo a
              ON a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id AND a.item_id=i.id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida' AND i.chave=%s""",
        (cid, aid, str(nonce))).fetchone()
    if prev:
        if (prev[1:5] != (conversa, uid, anexo.tipo, etiqueta)
                or prev[6:13] != (anexo.origem,anexo.mime,anexo.nome,anexo.sha256,cv[0],account[1],anexo.dados)):
            raise M.AnexoErro("Nonce pertence a outra tentativa.")
        if prev[13] != 'provider':
            raise M.AnexoErro("Nonce pertence a outra tentativa.")
        return None, 'aceito' if prev[14] else prev[5]
    pendente = env.conn.execute(
        """SELECT 1 FROM wa_evo_item i WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
           AND i.envio_estado='incerto'
           AND ((i.tipo_saida<>'texto' AND i.midia_fonte='laboratorio')
                OR (i.midia_fonte='provider' AND i.midia_ack_id IS NULL AND EXISTS (
                  SELECT 1 FROM wa_evo_saida_anexo a
                  WHERE a.company_id=i.company_id AND a.conta_id=i.conta_id
                    AND a.conversa_id=i.conversa_id AND a.item_id=i.id AND a.sha256=%s)))
           AND NOT EXISTS (
             SELECT 1 FROM wa_evo_resolucao_efetiva() r WHERE r.company_id=i.company_id
               AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id AND r.item_id=i.id) LIMIT 1""",
        (cid, aid, conversa, anexo.sha256)).fetchone()
    if pendente:
        raise M.AnexoErro("Há uma tentativa incerta deste anexo. Não reenvie o mesmo arquivo.")
    if cv[2] is None and consentimento is not True:
        raise M.AnexoErro("Confirme a autorização de primeiro contato.")
    # Outbound-only storage cap. Inbound has its separately enforced quota.
    usado = env.conn.execute(
        """SELECT coalesce(sum(octet_length(dados)),0) FROM wa_evo_saida_anexo
           WHERE company_id=%s AND conta_id=%s""", (cid, aid)).fetchone()[0]
    if usado + len(anexo.dados) > M.MAX_ACCOUNT:
        raise M.AnexoErro("Limite de anexos atingido.")
    if cv[2] is None:
        env.conn.execute("UPDATE wa_evo_conversa SET consentido_por=%s,consentido_em=now() WHERE company_id=%s AND id=%s",
                         (uid,cid,conversa))
    rid = C.uuid7()
    env.conn.execute(
        """INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,autor,envio_estado,tipo_saida,midia_fonte)
           VALUES(%s,%s,%s,%s,'saida',%s,%s,%s,'incerto',%s,'provider')""",
        (rid,cid,aid,conversa,str(nonce),etiqueta,uid,anexo.tipo))
    env.conn.execute(
        """INSERT INTO wa_evo_saida_anexo(item_id,company_id,conta_id,conversa_id,tipo,origem,mime,nome,dados,sha256,destino,conta_ref)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid,cid,aid,conversa,anexo.tipo,anexo.origem,anexo.mime,anexo.nome,anexo.dados,anexo.sha256,cv[0],account[1]))
    return rid, "incerto"


@dataclass(frozen=True, repr=False)
class Claim:
    token: UUID
    reserva: M.ReservaAnexo
    url: str
    payload: dict


def _binding(env, conversa, rid, nonce, identidade):
    _escopo(env)
    url, _key, inst = C._config(env)
    if not cloud_api.envio_real() or not isinstance(nonce, UUID):
        raise M.AnexoErro("Claim indisponível.")
    acc = C._conta(env, lock=True)
    cv = C._conversa(env, conversa, acc[0], lock=True) if acc else None
    if (not cv or cv[2] is None or not isinstance(identidade,T.Identidade)
            or identidade.conta_ref != acc[1] or identidade.owner_ref != acc[2]
            or identidade.instancia != inst or identidade.origin != T.origin(url)
            or (cv[1] and not C._vinculo_valido(env,cv[1],cv[0]))):
        raise M.AnexoErro("Conta, vínculo ou consentimento não confirmado.")
    _liberada(env, acc)
    cid, aid, uid = env.company_id, acc[0], env.user_id
    row = env.conn.execute(
        """SELECT i.chave,i.autor,i.tipo_saida,i.envio_estado,i.midia_token,i.midia_terminal_em,i.midia_ack_id,
                  a.origem,a.mime,a.nome,a.dados,a.sha256,a.destino,a.conta_ref
           FROM wa_evo_item i JOIN wa_evo_saida_anexo a ON a.company_id=i.company_id AND a.conta_id=i.conta_id
              AND a.conversa_id=i.conversa_id AND a.item_id=i.id AND a.tipo=i.tipo_saida
           WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s AND i.id=%s
             AND i.direcao='saida' AND i.tipo_saida<>'texto' AND i.midia_fonte='provider' FOR UPDATE OF i""",
        (cid,aid,conversa,rid)).fetchone()
    if not row or row[0] != str(nonce) or row[1] != uid or row[12:] != (cv[0],acc[1]):
        raise M.AnexoErro("Tentativa de mídia não confirmada.")
    chave, autor, tipo, estado, token, terminal, mid, origem, mime, nome, dados, sha, destino, ref = row
    reserva = M.ReservaAnexo(cid,aid,conversa,rid,UUID(chave),autor,ref,destino,sha,tipo,origem)
    anexo = M.Anexo(tipo,origem,mime,nome,bytes(dados),sha)
    usado = env.conn.execute(
        """SELECT coalesce(sum(octet_length(dados)),0) FROM wa_evo_saida_anexo
           WHERE company_id=%s AND conta_id=%s AND item_id<>%s""",(cid,aid,rid)).fetchone()[0]
    destino, payload = M.contrato(reserva,anexo,identidade,usado_conta=usado,confirmado=True)
    return reserva, estado, token, terminal, mid, destino, payload


def claim(env, conversa, rid, nonce, identidade):
    """Commit this transaction before any subsequent dispatch."""
    r, estado, previous, _terminal, _mid, url, payload = _binding(env,conversa,rid,nonce,identidade)
    if estado != "incerto" or previous is not None:
        return None
    token = uuid4()
    row = env.conn.execute(
        """UPDATE wa_evo_item SET midia_token=%s,midia_claim_em=clock_timestamp()
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s AND chave=%s
             AND tipo_saida=%s AND envio_estado='incerto' AND midia_token IS NULL
           RETURNING midia_token""",(token,r.empresa,r.conta,r.conversa,r.item,r.autor,str(r.nonce),r.tipo)).fetchone()
    return Claim(token,r,url,payload) if row and row[0]==token else None


def finalizar(env, original, identidade, resposta=None):
    """Record an actual ACK or terminal uncertainty; never expose provider delivery."""
    if not isinstance(original,Claim):
        raise M.AnexoErro("Claim não confirmado.")
    old = original.reserva
    r, estado, token, terminal, _mid, url, payload = _binding(env,old.conversa,old.item,old.nonce,identidade)
    if (estado!="incerto" or r!=old or token!=original.token or terminal is not None
            or url!=original.url or payload!=original.payload):
        raise M.AnexoErro("Claim não confirmado.")
    try:
        mid = M.confirmar_ack(r,resposta)
    except M.AnexoErro:
        mid = None
    # The account lock serializes authenticated webhook inserts. Conflicting
    # prior echoes cannot be accepted as evidence of this attempt.
    if mid and env.conn.execute(
            """SELECT 1 FROM wa_evo_item i LEFT JOIN wa_evo_media m
               ON m.company_id=i.company_id AND m.conta_id=i.conta_id AND m.conversa_id=i.conversa_id AND m.item_id=i.id
               WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida_externa' AND i.id_externo=%s
                 AND (i.conversa_id<>%s OR m.tipo IS DISTINCT FROM %s) LIMIT 1""",
            (r.empresa,r.conta,mid,r.conversa,r.tipo)).fetchone():
        mid = None
    row = env.conn.execute(
        """UPDATE wa_evo_item SET midia_terminal_em=clock_timestamp(),midia_ack_id=%s
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s AND chave=%s
             AND tipo_saida=%s AND envio_estado='incerto' AND midia_token=%s AND midia_terminal_em IS NULL
           RETURNING midia_ack_id""",(mid,r.empresa,r.conta,r.conversa,r.item,r.autor,str(r.nonce),r.tipo,token)).fetchone()
    if not row:
        raise M.AnexoErro("Claim não confirmado.")
    return "aceito" if row[0] is not None else "incerto"

def _transportar(claim, key, *, abrir=None):
    # Same nonredirecting/nonproxy HTTPS transport, with response size bound.
    # ACK payload may embed base64; allow only one bounded response.
    resposta = T._json("POST", claim.url, key, claim.payload, abrir=abrir,
                       limite=8 * 1024 * 1024)
    M.confirmar_ack(claim.reserva, resposta)
    return resposta


def _enviar(env_factory, conversa, nonce, dados, mime, nome, origem, *, confirmar, consentimento, abrir=None):
    # No provider call inside a DB transaction. Verify the account before
    # reservation and again before claim; no dispatch if the account changes.
    with env_factory() as env:
        _escopo(env)
        url, key, inst = C._config(env)
        _liberada(env, C._conta(env))
    identidade = T.verificar(url, key, inst, abrir=abrir)
    with env_factory() as env:
        rid, estado = reservar(env, conversa, nonce, dados, mime, nome, origem, identidade,
                               confirmar=confirmar, consentimento=consentimento)
    if not rid:
        return estado
    try:
        identidade2 = T.verificar(url, key, inst, abrir=abrir)
        if identidade != identidade2:
            return "incerto"
        with env_factory() as env:
            c = claim(env, conversa, rid, nonce, identidade2)
        if not c:
            return "incerto"
        with env_factory() as env:
            r, estado, token, terminal, _, destino, payload = _binding(env, conversa, rid, nonce, identidade2)
            url2, key2, inst2 = C._config(env)
            if (r != c.reserva or estado != "incerto" or token != c.token or terminal is not None
                    or payload != c.payload or destino != c.url or (url2,key2,inst2) != (url,key,inst)):
                return "incerto"
        if not habilitado() or not cloud_api.envio_real():
            return "incerto"
        try:
            resposta = _transportar(c, key, abrir=abrir)
        except Exception:  # noqa: BLE001 — unknown after one request; never retry
            resposta = None
        try:
            with env_factory() as env:
                return finalizar(env, c, identidade2, resposta)
        except Exception:  # noqa: BLE001 — only persist terminality, never repeat POST
            try:
                with env_factory() as env:
                    finalizar(env, c, identidade2, None)
            except Exception:  # noqa: BLE001 — commit uncertain, remain blocked
                pass
            return "incerto"
    except Exception:  # noqa: BLE001 — ambiguous commit or provider request never repeats
        return "incerto"


def enviar(*, user_id, company_id, **kwargs):
    def fresh():
        return C.db.pooled_env(user_id=user_id, company_id=company_id, company_ids=[company_id])
    return _enviar(fresh, **kwargs)


def arquivo(env, conversa, item):
    # Reads remain possible after disabling new sends; no lab data is exposed.
    C._exigir_conta(env)
    acc = C._conta(env)
    env.conn.execute("SELECT set_config('mooduo.evo_saida_empresa',%s,true)", (str(env.company_id),))
    if not acc or not C._conversa(env, conversa, acc[0]):
        raise M.AnexoErro("Mídia indisponível.")
    row = env.conn.execute(
        """SELECT a.mime,a.dados,a.tipo FROM wa_evo_saida_anexo a JOIN wa_evo_item i
             ON i.company_id=a.company_id AND i.conta_id=a.conta_id AND i.conversa_id=a.conversa_id AND i.id=a.item_id
           WHERE a.company_id=%s AND a.conta_id=%s AND a.conversa_id=%s AND a.item_id=%s
             AND i.midia_fonte='provider' AND i.tipo_saida=a.tipo""",
        (env.company_id,acc[0],conversa,item)).fetchone()
    if not row or not row[1] or len(row[1]) > M.MAX_BYTES:
        raise M.AnexoErro("Mídia indisponível.")
    return row[0],bytes(row[1]),row[2]
