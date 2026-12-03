"""Comissão e faturamento por profissional: relatório do menu Imprimir da lista de comandas/atendimentos
(``svc.ordem``). Vale para as linhas marcadas na lista (o filtro de período da lista define quais) ou para todas."""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter

ZERO = Decimal("0.00")


def _din(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def por_profissional(env, ordens) -> list[dict]:
    """Uma linha por profissional: comandas pagas (fechadas), faturamento, comissão, ticket médio e o que ainda está
    em aberto. Comanda cancelada não entra; comanda sem profissional vai em «(sem profissional)»."""
    grupos: dict = {}
    for o in ordens:
        if o.estado == "cancelada":
            continue
        pid = o.funcionario_id or None
        g = grupos.setdefault(pid, {"profissional": "", "pagas": 0, "faturamento": ZERO, "comissao": ZERO,
                                    "abertas": 0, "em_aberto": ZERO})
        total = _din(o.total)
        if o.estado == "fechada":
            g["pagas"] += 1
            g["faturamento"] += total
            g["comissao"] += sum((_din(i.comissao_valor) for i in env["svc.item"].search(
                Filter.eq("ordem_id", o.id), limit=2000)), ZERO)
        else:
            g["abertas"] += 1
            g["em_aberto"] += total
    for pid, g in grupos.items():
        pessoa = env["core.parceiro"].browse([pid]) if pid else None
        g["profissional"] = (pessoa.display_name if pessoa else "") or "(sem profissional)"
        g["ticket"] = (g["faturamento"] / g["pagas"]).quantize(Decimal("0.01")) if g["pagas"] else ZERO
        g["liquido"] = g["faturamento"] - g["comissao"]
    return sorted(grupos.values(), key=lambda g: (-g["faturamento"], g["profissional"]))


def periodo(ordens) -> tuple:
    datas = [o.data_entrada for o in ordens if o.data_entrada]
    return (min(datas), max(datas)) if datas else (None, None)
