"""Synthetic observation/projection only; never a runtime status, receipt or dedup route."""
from __future__ import annotations

import hmac
import os
import re
from datetime import datetime, timezone

from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_receipts as R
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests._banco_teste import e_banco_de_teste

KINDS = {"imageMessage": "imagem", "audioMessage": "audio", "documentMessage": "documento"}


def _escopo(env, sistema):
    if os.getenv("MOODUO_TEST_EVOLUTION_TYPED_EVIDENCE")!="1":
        raise M.AnexoErro("Evidência de laboratório desativada.")
    nome,papel=env.conn.execute("SELECT current_database(),current_user").fetchone()
    if not e_banco_de_teste(nome) or papel!=os.getenv("MOODUO_TEST_DB_USER"):
        raise M.AnexoErro("Banco de laboratório não confirmado.")
    if sistema:
        if env.user_id is not None or tuple(env.company_ids)!=(env.company_id,):
            raise M.AnexoErro("Escopo de webhook não confirmado.")
        env.conn.execute("SELECT set_config('mooduo.evo_obs_lab','1',true)")
    else:
        C._admin(env)
    env.conn.execute(
        "SELECT set_config('mooduo.evo_obs_lab_empresa',%s,true),set_config('mooduo.evo_saida_empresa',%s,true)",
        (str(env.company_id),str(env.company_id)))


def _provider_id(env, aid):
    row=env.conn.execute("SELECT provider_id FROM wa_evo_conta WHERE company_id=%s AND id=%s AND ativo",
                         (env.company_id,aid)).fetchone()
    return row[0] if row else None


def _external(env,aid,mid):
    return env.conn.execute(
        """SELECT i.id,i.conversa_id,c.contato,m.tipo FROM wa_evo_item i
           JOIN wa_evo_conversa c ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
           LEFT JOIN wa_evo_media m ON m.company_id=i.company_id AND m.conta_id=i.conta_id
             AND m.conversa_id=i.conversa_id AND m.item_id=i.id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida_externa' AND i.id_externo=%s""",
        (env.company_id,aid,mid)).fetchall()


def _echo(data, earliest):
    if not isinstance(data,dict):
        return None
    kind=data.get("messageType")
    tipo=KINDS.get(kind) if isinstance(kind,str) else None
    key=data.get("key")
    msg=data.get("message")
    stamp=data.get("messageTimestamp")
    if isinstance(stamp,str) and stamp.isascii() and stamp.isdecimal() and 1<=len(stamp)<=12:
        stamp=int(stamp)
    if (not tipo or not isinstance(key,dict) or key.get("fromMe") is not True
            or not isinstance(msg,dict) or not isinstance(msg.get(kind),dict)
            or type(stamp) is not int or stamp<int(earliest.timestamp())
            or stamp>int(datetime.now(timezone.utc).timestamp())+300):
        return None
    numero=T.numero_entrada(key)
    mid=key.get("id")
    if not numero or not isinstance(mid,str) or not T.MSG_ID.fullmatch(mid):
        return None
    return mid,numero,tipo


def observar(env,account_id,segredo,payload,identity):
    """A fixture-authenticated observation, after an exact synthetic typed ACK.

    No calls to the provider or the actual webhook endpoint. No raw payload,
    bytes, media keys/URLs, legacy receipt or message mutation is persisted.
    """
    _escopo(env,sistema=True)
    url,_key,inst=C._config(env)
    acc=C._conta(env,lock=True)
    if (not acc or acc[0]!=account_id or not isinstance(segredo,str) or not re.fullmatch(r"[0-9a-f]{64}",segredo)
            or not hmac.compare_digest(segredo,C._secret(env.company_id,account_id))
            or not isinstance(identity,T.Identidade) or identity.conta_ref!=acc[1]
            or identity.owner_ref!=acc[2] or identity.instancia!=inst
            or identity.origin!=T.origin(url) or identity.provider_id!=_provider_id(env,account_id)
            or not isinstance(payload,dict) or payload.get("instance")!=inst
            or T.owner_ref(payload.get("sender"))!=acc[2]):
        return False
    evento=payload.get("event")
    nivel,tipo=None,None
    if evento=="messages.upsert":
        parsed=_echo(payload.get("data"),acc[4])
        if not parsed:
            return False
        mid,numero,tipo=parsed
    elif evento=="messages.update" and R.habilitado():
        parsed=R.interpretar(payload.get("data"),identity.provider_id)
        if not parsed:
            return False
        mid,numero,nivel=parsed
    else:
        return False
    rows=env.conn.execute(
        """SELECT i.id,i.conversa_id,i.tipo_saida,a.destino,a.conta_ref,c.consentido_em
           FROM wa_evo_item i JOIN wa_evo_saida_anexo a ON a.company_id=i.company_id AND a.conta_id=i.conta_id
             AND a.conversa_id=i.conversa_id AND a.item_id=i.id AND a.tipo=i.tipo_saida
           JOIN wa_evo_conversa c ON c.company_id=i.company_id AND c.conta_id=i.conta_id AND c.id=i.conversa_id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida' AND i.tipo_saida<>'texto'
             AND i.envio_estado='incerto' AND i.midia_token IS NOT NULL AND i.midia_terminal_em IS NOT NULL
             AND i.midia_ack_id=%s AND c.contato=a.destino""",(env.company_id,account_id,mid)).fetchall()
    if len(rows)!=1:
        return False
    item,cv,tipo_real,dest,ref,consentido=rows[0]
    if dest!=numero or ref!=identity.conta_ref or consentido is None or (tipo is not None and tipo!=tipo_real):
        return False
    externos=_external(env,account_id,mid)
    if any(row[1:]!=(cv,dest,tipo_real) for row in externos) or len(externos)>1:
        return False
    # A document echo is currently not persisted by the legacy receiver. Never
    # invent its row, infer a type from text, or hide a genuine existing message.
    eco=externos[0][0] if tipo is not None and len(externos)==1 else None
    if evento=="messages.upsert" and eco is None:
        return False
    env.conn.execute(
        """INSERT INTO wa_evo_midia_obs_lab(item_id,company_id,conta_id,conversa_id,tipo,ack_id,provider_id,conta_ref,destino,eco_item_id,nivel)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT(item_id) DO UPDATE SET
             eco_item_id=coalesce(wa_evo_midia_obs_lab.eco_item_id,excluded.eco_item_id),
             nivel=greatest(wa_evo_midia_obs_lab.nivel,excluded.nivel)""",
        (item,env.company_id,account_id,cv,tipo_real,mid,identity.provider_id,ref,dest,eco,nivel))
    return True


def ler_lab(env,conversa):
    """Laboratory-only projection. Never returns an operational sent/read/dedup flag."""
    _escopo(env,sistema=False)
    C._config(env)
    acc=C._conta(env)
    cv=C._conversa(env,conversa,acc[0]) if acc else None
    if not cv:
        raise M.AnexoErro("Conversa indisponível.")
    pid=_provider_id(env,acc[0])
    rows=env.conn.execute(
        """SELECT i.id,i.tipo_saida,i.envio_estado,i.midia_token,i.midia_terminal_em,i.midia_ack_id,
                  a.destino,a.conta_ref,o.ack_id,o.tipo,o.destino,o.conta_ref,o.provider_id,o.eco_item_id,o.nivel
           FROM wa_evo_item i LEFT JOIN wa_evo_saida_anexo a
            ON a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id AND a.item_id=i.id
           LEFT JOIN wa_evo_midia_obs_lab o ON o.company_id=i.company_id AND o.conta_id=i.conta_id
            AND o.conversa_id=i.conversa_id AND o.item_id=i.id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
             AND i.direcao='saida' AND i.tipo_saida<>'texto'
           ORDER BY i.criada_em DESC,i.id DESC LIMIT 100""",(env.company_id,acc[0],conversa)).fetchall()
    result=[]
    for item,tipo,legado,token,terminal,mid,pn,ref,obs_id,obs_tipo,obs_pn,obs_ref,obs_pid,eco,nivel in rows:
        if pn!=cv[0] or ref!=acc[1]:
            estado="vinculo_invalido"
        elif legado=="nao_enviado" and token is None:
            estado="cancelado_antes_disparo"
        elif token is None:
            estado="reservado"
        elif terminal is None:
            estado="claim_sem_prova"
        elif mid is None:
            estado="terminal_incerto"
        else:
            estado="aceite_sintetico"
        candidato,rank=None,None
        if (estado=="aceite_sintetico" and cv[2] is not None and obs_id==mid and obs_tipo==tipo
                and obs_pn==pn and obs_ref==ref and obs_pid==pid):
            externos=_external(env,acc[0],mid)
            if len(externos)<=1 and all(row[1:]==(conversa,pn,tipo) for row in externos):
                if eco is not None and externos and externos[0][0]==eco:
                    candidato=str(eco)
                rank=nivel
        result.append({"id":str(item),"tipo":tipo,"estado_legado":legado,"estado_lab":estado,
                       "eco_candidato_lab":candidato,"recibo_sintetico_lab":rank,
                       "entrega_real":None,"dedup_real":False})
    return result
