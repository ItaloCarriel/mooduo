"""Only a synthetic typed claim/ACK. No provider methods, credentials, POST or dispatcher."""
from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import UUID, uuid4

from mooduo.addons.mooduo_whatsapp import cloud_api
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests import evolution_real_attachment_lab as L


@dataclass(frozen=True, repr=False)
class Claim:
    token: UUID
    reserva: M.ReservaAnexo
    url_offline: str
    payload_offline: dict


def _binding(env, conversa, rid, nonce, identidade):
    if os.getenv("MOODUO_TEST_EVOLUTION_TYPED_CLAIM") != "1":
        raise M.AnexoErro("Claim de laboratório desativado.")
    L.escopo(env)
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
    cid, aid, uid = env.company_id, acc[0], env.user_id
    env.conn.execute("SELECT set_config('mooduo.evo_midia_claim_lab','1',true)")
    row = env.conn.execute(
        """SELECT i.chave,i.autor,i.tipo_saida,i.envio_estado,i.midia_token,i.midia_terminal_em,i.midia_ack_id,
                  a.origem,a.mime,a.nome,a.dados,a.sha256,a.destino,a.conta_ref
           FROM wa_evo_item i JOIN wa_evo_saida_anexo a ON a.company_id=i.company_id AND a.conta_id=i.conta_id
              AND a.conversa_id=i.conversa_id AND a.item_id=i.id AND a.tipo=i.tipo_saida
           WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s AND i.id=%s
             AND i.direcao='saida' AND i.tipo_saida<>'texto' FOR UPDATE OF i""",
        (cid,aid,conversa,rid)).fetchone()
    if not row or row[0] != str(nonce) or row[1] != uid or row[12:] != (cv[0],acc[1]):
        raise M.AnexoErro("Tentativa de mídia não confirmada.")
    chave, autor, tipo, estado, token, terminal, mid, origem, mime, nome, dados, sha, destino, ref = row
    reserva = M.ReservaAnexo(cid,aid,conversa,rid,UUID(chave),autor,ref,destino,sha,tipo,origem)
    anexo = M.Anexo(tipo,origem,mime,nome,bytes(dados),sha)
    usado = env.conn.execute(
        """SELECT coalesce(sum(octet_length(dados)),0) FROM wa_evo_saida_anexo
           WHERE company_id=%s AND conta_id=%s AND item_id<>%s""",(cid,aid,rid)).fetchone()[0]
    destino_offline, payload = M.contrato(reserva,anexo,identidade,usado_conta=usado,confirmado=True)
    return reserva, estado, token, terminal, mid, destino_offline, payload


def claim(env, conversa, rid, nonce, identidade):
    """Commit this transaction before any subsequent synthetic finalization."""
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


def finalizar(env, original, identidade, resposta_sintetica=None):
    """Record a synthetic ACK or terminal uncertainty; never expose provider delivery."""
    if not isinstance(original,Claim):
        raise M.AnexoErro("Claim não confirmado.")
    old = original.reserva
    r, estado, token, terminal, _mid, url, payload = _binding(env,old.conversa,old.item,old.nonce,identidade)
    if (estado!="incerto" or r!=old or token!=original.token or terminal is not None
            or url!=original.url_offline or payload!=original.payload_offline):
        raise M.AnexoErro("Claim não confirmado.")
    try:
        mid = M.confirmar_ack(r,resposta_sintetica)
    except M.AnexoErro:
        mid = None
    row = env.conn.execute(
        """UPDATE wa_evo_item SET midia_terminal_em=clock_timestamp(),midia_ack_id=%s
           WHERE company_id=%s AND conta_id=%s AND conversa_id=%s AND id=%s AND autor=%s AND chave=%s
             AND tipo_saida=%s AND envio_estado='incerto' AND midia_token=%s AND midia_terminal_em IS NULL
           RETURNING midia_ack_id""",(mid,r.empresa,r.conta,r.conversa,r.item,r.autor,str(r.nonce),r.tipo,token)).fetchone()
    if not row:
        raise M.AnexoErro("Claim não confirmado.")
    return "aceite_sintetico" if row[0] is not None else "incerto"
