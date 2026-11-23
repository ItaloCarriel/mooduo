"""Controle de lote de medicamentos e vacinas (produto com "Controla lote" marcado).

* **Entrada**: o movimento precisa trazer lote e validade.
* **Saída sem lote**: o sistema escolhe o lote com saldo que vence primeiro (FEFO).
* **Vencimentos**: lotes com saldo que vencem dentro de um prazo (usado nos avisos do pet shop).

Os saldos são lidos dos movimentos de estoque; não há tabela de lotes separada.
"""

from __future__ import annotations

from datetime import timedelta

from mooduo import clock


def saldo_por_lote(env, produto_id, ponto_id=None) -> list[dict]:
    """Lotes com saldo positivo do produto, do que vence primeiro para o que vence por último."""
    cond, params = "m.produto_id = %s", [produto_id]
    if ponto_id:
        cond += " AND m.ponto_id = %s"
        params.append(ponto_id)
    rows = env.conn.execute(
        f"""SELECT m.lote, m.validade, sum(m.quantidade)
              FROM estoque_movimento m
             WHERE {cond} AND m.lote IS NOT NULL AND m.lote <> ''
             GROUP BY m.lote, m.validade
            HAVING sum(m.quantidade) > 0
             ORDER BY m.validade NULLS LAST, m.lote""", params).fetchall()
    return [{"lote": lote, "validade": validade, "saldo": saldo} for lote, validade, saldo in rows]


def escolher_lote(env, produto_id, ponto_id=None) -> dict | None:
    """FEFO: o lote com saldo que vence primeiro. None se não há lote com saldo."""
    lotes = saldo_por_lote(env, produto_id, ponto_id)
    return lotes[0] if lotes else None


def vencendo(env, dias: int = 30) -> list[dict]:
    """Lotes de produtos que controlam lote, com saldo, que vencem até ``dias`` a partir de hoje."""
    limite = clock.now().date() + timedelta(days=dias)
    rows = env.conn.execute(
        """SELECT p.nome, m.lote, m.validade, sum(m.quantidade)
             FROM estoque_movimento m
             JOIN core_produto p ON p.id = m.produto_id
            WHERE p.controla_lote AND m.lote IS NOT NULL AND m.lote <> ''
              AND m.validade IS NOT NULL AND m.validade <= %s
            GROUP BY p.nome, m.lote, m.validade
           HAVING sum(m.quantidade) > 0
            ORDER BY m.validade, p.nome""", (limite,)).fetchall()
    return [{"produto": nome, "lote": lote, "validade": validade, "saldo": saldo}
            for nome, lote, validade, saldo in rows]


def lote_hook(model, vals, rec):
    """Gancho de criação do movimento: aplica a regra de lote do produto."""
    if rec is not None:                       # alteração de movimento existente: não mexe
        return vals
    produto_id = vals.get("produto_id")
    if not produto_id:
        return vals
    produto = model.env["core.produto"].browse([produto_id])
    if not produto or not getattr(produto, "controla_lote", False):
        return vals
    tipo = vals.get("tipo")
    sem_lote = not str(vals.get("lote") or "").strip()
    if tipo == "entrada":
        if sem_lote:
            raise ValueError(f"{produto.nome} controla lote: informe o lote da entrada.")
        if not vals.get("validade"):
            raise ValueError(f"{produto.nome} controla lote: informe a validade do lote.")
    elif tipo == "saida" and sem_lote:
        lote = escolher_lote(model.env, produto_id, vals.get("ponto_id"))
        if lote:
            vals["lote"] = lote["lote"]
            vals["validade"] = lote["validade"]
    return vals
