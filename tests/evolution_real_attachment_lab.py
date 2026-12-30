"""Test-only reservation against the candidate real ledger schema. No POST or route."""
from __future__ import annotations

import os
from uuid import UUID

from mooduo.addons.mooduo_whatsapp import cloud_api
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests._banco_teste import e_banco_de_teste


def escopo(env):
    if os.getenv("MOODUO_TEST_EVOLUTION_REAL_LEDGER") != "1":
        raise M.AnexoErro("Laboratório desativado.")
    dbname, role = env.conn.execute("SELECT current_database(),current_user").fetchone()
    if not e_banco_de_teste(dbname) or role != os.getenv("MOODUO_TEST_DB_USER"):
        raise M.AnexoErro("Banco de laboratório não confirmado.")
    C._admin(env)
    env.conn.execute("SELECT set_config('mooduo.evo_saida_empresa',%s,true)", (str(env.company_id),))


def reservar(env, conversa, nonce, dados, mime, nome, origem, identidade, *, confirmar, consentimento):
    """Only a synthetic company fixture may enter; reserve and attach share one transaction."""
    escopo(env)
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
    etiqueta = {"imagem": "Imagem", "audio": "Áudio", "documento": "Documento"}[anexo.tipo]
    prev = env.conn.execute(
        """SELECT i.id,i.conversa_id,i.autor,i.tipo_saida,i.corpo,i.envio_estado,
                  a.origem,a.mime,a.nome,a.sha256,a.destino,a.conta_ref,a.dados
           FROM wa_evo_item i LEFT JOIN wa_evo_saida_anexo a
              ON a.company_id=i.company_id AND a.conta_id=i.conta_id AND a.conversa_id=i.conversa_id AND a.item_id=i.id
           WHERE i.company_id=%s AND i.conta_id=%s AND i.direcao='saida' AND i.chave=%s""",
        (cid, aid, str(nonce))).fetchone()
    if prev:
        if (prev[1:5] != (conversa, uid, anexo.tipo, etiqueta)
                or prev[6:] != (anexo.origem,anexo.mime,anexo.nome,anexo.sha256,cv[0],account[1],anexo.dados)):
            raise M.AnexoErro("Nonce pertence a outra tentativa.")
        return prev[0], prev[5]
    pendente = env.conn.execute(
        """SELECT 1 FROM wa_evo_item i WHERE i.company_id=%s AND i.conta_id=%s AND i.conversa_id=%s
           AND i.envio_estado='incerto' AND NOT EXISTS (
             SELECT 1 FROM wa_evo_resolucao_manual r WHERE r.company_id=i.company_id
               AND r.conta_id=i.conta_id AND r.conversa_id=i.conversa_id AND r.item_id=i.id) LIMIT 1""",
        (cid, aid, conversa)).fetchone()
    if pendente:
        raise M.AnexoErro("Há tentativa incerta; não reenvie.")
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
        """INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,autor,envio_estado,tipo_saida)
           VALUES(%s,%s,%s,%s,'saida',%s,%s,%s,'incerto',%s)""",
        (rid,cid,aid,conversa,str(nonce),etiqueta,uid,anexo.tipo))
    env.conn.execute(
        """INSERT INTO wa_evo_saida_anexo(item_id,company_id,conta_id,conversa_id,tipo,origem,mime,nome,dados,sha256,destino,conta_ref)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid,cid,aid,conversa,anexo.tipo,anexo.origem,anexo.mime,anexo.nome,anexo.dados,anexo.sha256,cv[0],account[1]))
    return rid, "incerto"
