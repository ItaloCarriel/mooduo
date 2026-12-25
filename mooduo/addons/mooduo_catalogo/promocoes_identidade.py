"""Identidade comercial de promoções, sem coletar documento do consumidor.

Somente um cadastro ativo da empresa, marcado cliente e não genérico. O
adaptador autoriza o pedido e, na loja, autentica e comprova o vínculo.
"""
from __future__ import annotations

from uuid import UUID

from psycopg.errors import LockNotAvailable


def cliente_identificado(env, parceiro_id, *, bloquear=False) -> str:
    if not parceiro_id:
        return ""
    try:
        pid = UUID(str(parceiro_id))
    except (ValueError, TypeError, AttributeError):
        return ""
    try:
        # NOWAIT: o checkout pode já deter locks da conta e do parceiro.
        # A transação da reserva não aguarda alteração de cadastro em ordem inversa.
        with env.conn.transaction():
            row = env.conn.execute(
                "SELECT id,nome,cpf_cnpj FROM core_parceiro WHERE company_id=%s AND id=%s "
                "AND ativo AND eh_cliente AND deleted_at IS NULL" + (" FOR SHARE NOWAIT" if bloquear else ""),
                (env.company_id, pid)).fetchone()
    except LockNotAvailable:
        raise ValueError("O cadastro do cliente está em atualização. Revise o pedido antes de cobrar.") from None
    if not row:
        return ""
    nome = " ".join((row[1] or "").casefold().split())
    documento = "".join(c for c in (row[2] or "") if c.isdigit())
    if (not nome or nome in {"consumidor final", "consumidor não identificado"}
            or (documento and set(documento) == {"0"})):
        return ""
    return str(row[0])
