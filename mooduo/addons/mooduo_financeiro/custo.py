"""Custo médio do estoque e crédito de imposto embutido na compra, para valorizar baixas e ajustes.

O custo médio é móvel e vem do próprio livro de estoque (``estoque.movimento``), na ordem em que os movimentos
aconteceram: a entrada com custo recalcula a média, a saída só diminui o saldo. Sem entrada com custo (item novo ou
saldo inicial), cai no custo médio de compra do cadastro e, por fim, no último valor de compra.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

ZERO = Decimal("0")
CENT = Decimal("0.01")
SEIS = Decimal("0.000001")


def _d(v) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:  # noqa: BLE001
        return ZERO


def custo_medio(env, produto_id) -> Decimal:
    """Custo unitário médio atual do item (0 se não houver nenhuma referência de custo)."""
    saldo, media = ZERO, None
    if "estoque.movimento" in env:
        rows = env.conn.execute(
            "SELECT quantidade, custo_unitario FROM estoque_movimento WHERE company_id = %s AND produto_id = %s "
            "ORDER BY criado_em, id", (env.company_id, produto_id)).fetchall()
        for q, custo in rows:
            q = _d(q)
            if q > 0 and custo is not None and _d(custo) >= 0:
                media = _d(custo) if (saldo <= 0 or media is None) else (saldo * media + q * _d(custo)) / (saldo + q)
            saldo += q
    if media is not None and media > 0:
        return media.quantize(SEIS, ROUND_HALF_UP)
    prod = env["core.produto"].browse([produto_id])
    if not prod:
        return ZERO
    for campo in ("custo_medio_compra", "valor_compra"):
        v = _d(getattr(prod, campo, None)) if campo in type(prod)._fields else ZERO
        if v > 0:
            return v.quantize(SEIS, ROUND_HALF_UP)
    return ZERO


def credito_por_unidade(env, produto_id) -> dict:
    """Crédito de ICMS, PIS e COFINS aproveitado por unidade nas NF-e de entrada confirmadas do item (média ponderada)."""
    out = {"icms": ZERO, "pis": ZERO, "cofins": ZERO}
    if "entrada.item" not in env:
        return out
    itens = list(env["entrada.item"].search(Filter.eq("produto_id", produto_id), limit=100000))
    if not itens:
        return out
    notas = {n.id: n.estado for n in env["entrada.nota"].search(
        Filter.in_("id", list({i.nota_id for i in itens})), limit=100000)}
    qtd = ZERO
    soma = {"icms": ZERO, "pis": ZERO, "cofins": ZERO}
    for i in itens:
        if notas.get(i.nota_id) != "confirmada" or _d(i.qtd_estoque) <= 0:
            continue
        qtd += _d(i.qtd_estoque)
        soma["icms"] += _d(i.icms_credito)
        soma["pis"] += _d(i.pis_credito)
        soma["cofins"] += _d(i.cofins_credito)
    if qtd > 0:
        out = {k: v / qtd for k, v in soma.items()}
    return out
