"""Emissor privado, desabilitado: candidato assinado de reserva durável.

Uso apenas em futuro processo isolado, sem rota, agenda ou CLI. A conexão
deve ser própria e estar ociosa. A assinatura não autoriza resgate/cobrança.
"""
from __future__ import annotations

import hashlib
from uuid import UUID

from psycopg.pq import TransactionStatus

from mooduo import clock
from mooduo.orm import AccessError, Environment

from ..mooduo_catalogo import promocoes_offline as O, promocoes_offline_voucher as V, promocoes_uso as U
from . import promocoes_offline as P


def _candidato(env, referencia, chave, fp):
    cid = env.company_id
    # Leitura da reserva que já existia no início da conexão independente.
    uso = U._buscar(env, cid, "pdv", referencia)
    if not uso or uso["estado"] != "reservado" or not referencia.startswith(O.PREFIXO):
        raise ValueError("Reserva offline não encontrada nesta empresa.")
    d = uso["snapshot"]["documento"]
    # Usa a mesma ordem de locks de uma nova preparação no PDV. Não reserva
    # novamente: a preparação revalida a venda real e a impressão anterior.
    r = P.preparar(env, d["venda"], uuid_local=d["uuid_local"], forma_id=d["forma"],
                   total_esperado=uso["liquido"])
    if r["uso_id"] != str(uso["id"]) or not r["vigente"]:
        raise ValueError("Reserva offline expirou ou a venda mudou.")
    uso = U._buscar(env, cid, "pdv", referencia)
    agora = clock.now()
    ledger = env.conn.execute("SELECT regra_id,item,quantidade,desconto FROM catalogo_promocao_consumo "
                              "WHERE company_id=%s AND uso_id=%s ORDER BY regra_id,item",
                              (cid, uso["id"])).fetchall()
    # Não começar a emitir após pausa, encerramento ou mudança de condição.
    ids = sorted({x[0] for x in ledger})
    if not ids or len(env.conn.execute(
        "SELECT r.id FROM catalogo_promocao_regra r JOIN catalogo_promocao c "
        "ON (c.company_id,c.id)=(r.company_id,r.promocao_id) WHERE r.company_id=%s "
        "AND r.id=ANY(%s::uuid[]) AND c.estado='liberada' AND c.inicio<=%s AND c.fim>%s "
        "ORDER BY r.id FOR SHARE OF r,c NOWAIT",
        (cid, ids, agora, agora),
    ).fetchall()) != len(ids):
        raise ValueError("Campanha offline não está mais ativa.")
    # Mantém as campanhas estáveis até o commit do candidato.
    payload = V._payload(uso, ledger, fp, agora)
    anterior = env.conn.execute(
        "SELECT impressao,chave_sha256,payload,payload_sha256,assinatura,autor_id "
        "FROM catalogo_promocao_offline_voucher WHERE company_id=%s AND uso_id=%s",
        (cid, uso["id"]),
    ).fetchone()
    digest = hashlib.sha256(payload).hexdigest()
    if anterior:
        if (anterior[0] != uso["impressao"] or anterior[1] != fp or anterior[2] != payload
                or anterior[3] != digest or anterior[5] != env.user_id):
            raise ValueError("Candidato offline existente diverge da reserva ou do emissor.")
        assinatura = anterior[4]
    else:
        assinatura = chave.sign(V.DOMINIO + payload)
        env.conn.execute(
            "INSERT INTO catalogo_promocao_offline_voucher "
            "(company_id,uso_id,autor_id,impressao,chave_sha256,payload,payload_sha256,assinatura,emitido_em,expira_em) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (cid, uso["id"], env.user_id, uso["impressao"], fp, payload, digest, assinatura, agora,
             V._hora(d["expira_em"])),
        )
    V.verificar(payload, assinatura, esperado=payload)
    # Nunca devolve a credencial privada ou o snapshot com custo.
    return {"uso_id": str(uso["id"]), "payload": payload.hex(), "assinatura": assinatura.hex(),
            "permite_cobrar_offline": False}


def emitir(conn, *, empresa, autor, uuid_local):
    """Retorna candidato somente após commit independente síncrono."""
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("Emissor offline exige conexão própria e ociosa, sem savepoint.")
    empresa, autor = UUID(O._uuid(empresa)), UUID(O._uuid(autor))
    referencia = O.PREFIXO + O._uuid(uuid_local)
    chave, fp = V._credencial()
    with conn.transaction():
        conn.execute("SET LOCAL synchronous_commit=on")
        if not conn.execute(
            "SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id "
            "JOIN core_company c ON c.id=uc.company_id WHERE u.id=%s AND c.id=%s "
            "AND u.ativo AND u.is_admin AND c.ativo FOR SHARE OF u,uc,c NOWAIT",
            (autor, empresa),
        ).fetchone():
            raise AccessError("Administrador ativo vinculado à empresa obrigatório.")
        env = Environment(conn, user_id=autor, company_id=empresa, company_ids=[empresa])
        env.apply_db_context()
        candidato = _candidato(env, referencia, chave, fp)
    return candidato
