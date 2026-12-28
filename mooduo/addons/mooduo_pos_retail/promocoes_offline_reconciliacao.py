"""Triagem interna de uma alegação de venda offline, não baixa ou resgate.

Não é rota nem autorização de pagamento. O recibo registra uma declaração
de um administrador vinculado. Terminal e hora declarados não são provas.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from uuid import UUID

from psycopg.pq import TransactionStatus

from mooduo.orm import AccessError, Environment

from ..mooduo_catalogo import promocoes_offline as O, promocoes_offline_voucher as V, promocoes_uso as U


def _conferir(uso, ledger, voucher, payload, assinatura, total):
    """Revalidar bytes do candidato comprometido, não recotar após uma alegação."""
    impressao, fingerprint, dados, digest, sig, emitido_em, expira_em = voucher
    _, fp = V._publica()
    esperado = V._payload(uso, ledger, fp, emitido_em)
    if (fingerprint != fp or impressao != uso["impressao"] or dados != esperado
            or payload != dados or sig != assinatura or digest != hashlib.sha256(esperado).hexdigest()
            or expira_em != V._hora(uso["snapshot"]["documento"]["expira_em"])):
        raise ValueError("Alegação não corresponde ao candidato assinado.")
    V.verificar(payload, assinatura, esperado=esperado)
    doc = json.loads(esperado)
    if str(total) != doc["liquido_centavos"]:
        raise ValueError("Valor declarado diverge da cesta assinada.")
    return doc


def _campos(payload, assinatura, terminal, ocorrido_em, total_centavos):
    if (not isinstance(payload, bytes) or not 0 < len(payload) <= V.MAX_BYTES
            or not isinstance(assinatura, bytes) or len(assinatura) != 64):
        raise ValueError("Candidato offline inválido.")
    if not isinstance(total_centavos, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", total_centavos):
        raise ValueError("Valor declarado deve ser em centavos inteiros positivos.")
    return UUID(O._uuid(terminal)), V._hora(ocorrido_em), int(total_centavos)


def registrar(conn, *, empresa, autor, uuid_local, payload, assinatura,
             terminal_declarado, ocorrido_em_declarado, total_centavos):
    """Recepção idempotente após commit síncrono; não decide se houve pagamento."""
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("Triagem offline exige conexão própria e ociosa, sem savepoint.")
    if os.environ.get("MOODUO_PROMO_OFFLINE_TRIAGEM") != "1":
        raise RuntimeError("Triagem de alegações offline desabilitada.")
    empresa, autor, local = map(lambda x: UUID(O._uuid(x)), (empresa, autor, uuid_local))
    terminal, ocorrido, total = _campos(payload, assinatura, terminal_declarado,
                                       ocorrido_em_declarado, total_centavos)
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
        U._lock(env, "pdv")
        uso = U._buscar(env, empresa, "pdv", O.PREFIXO + str(local))
        if not uso or uso["estado"] != "reservado":
            raise ValueError("Reserva offline não encontrada.")
        voucher = conn.execute(
            "SELECT impressao,chave_sha256,payload,payload_sha256,assinatura,emitido_em,expira_em "
            "FROM catalogo_promocao_offline_voucher WHERE company_id=%s AND uso_id=%s",
            (empresa, uso["id"]),
        ).fetchone()
        if not voucher:
            raise ValueError("Candidato offline não encontrado.")
        ledger = conn.execute(
            "SELECT regra_id,item,quantidade,desconto FROM catalogo_promocao_consumo "
            "WHERE company_id=%s AND uso_id=%s ORDER BY regra_id,item",
            (empresa, uso["id"]),
        ).fetchall()
        doc = _conferir(uso, ledger, voucher, payload, assinatura, total)
        venda = UUID(doc["venda"])
        dados = (local, venda, voucher[3], autor, terminal, ocorrido, total)
        anterior = conn.execute(
            "SELECT uuid_local,venda_id,payload_sha256,autor_id,terminal_declarado,"
            "ocorrido_em_declarado,total_centavos,recebido_em "
            "FROM catalogo_promocao_offline_reconciliacao WHERE company_id=%s AND uso_id=%s",
            (empresa, uso["id"]),
        ).fetchone()
        if anterior:
            if anterior[:7] != dados:
                raise ValueError("Alegação anterior divergente; não repetir, requer conferência.")
            recebido = anterior[7]
        else:
            recebido = conn.execute(
                "INSERT INTO catalogo_promocao_offline_reconciliacao "
                "(company_id,uso_id,uuid_local,venda_id,payload_sha256,autor_id,terminal_declarado,"
                "ocorrido_em_declarado,total_centavos) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING recebido_em",
                (empresa, uso["id"], *dados),
            ).fetchone()[0]
        recibo = {"uso_id": str(uso["id"]), "uuid_local": str(local), "estado": "pendente",
                  "recebido_em": O._instante(recebido),
                  "dentro_vigencia_declarada": V._hora(doc["inicio"]) <= ocorrido < V._hora(doc["fim"]),
                  "tempo_comprovado": False, "terminal_comprovado": False,
                  "pagamento_comprovado": False, "permite_cobrar_offline": False}
    return recibo
