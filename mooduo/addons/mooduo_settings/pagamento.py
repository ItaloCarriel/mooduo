"""Formas e condições de pagamento (Configurações › Operação).

* **Forma de pagamento**: como o dinheiro chega ou sai (dinheiro, PIX, cartão, boleto…).
* **Condição de pagamento**: como o valor se divide no tempo — uma linha por parcela, com os dias a contar da data
  do documento e o percentual do total. As linhas somam 100%. Ex.: ``30/60/90`` = três linhas de 33,33% em 30, 60 e 90 dias.

``gerar_parcelas`` transforma uma condição, um total e uma data nas parcelas (número, vencimento, valor); a última
parcela absorve o arredondamento, então a soma sempre bate com o total.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

TIPOS_FORMA = [
    ("dinheiro", "Dinheiro"), ("pix", "PIX"), ("cartao_credito", "Cartão de crédito"), ("cartao_debito", "Cartão de débito"),
    ("boleto", "Boleto"), ("transferencia", "Transferência"), ("cheque", "Cheque"), ("crediario", "Crediário (loja)"),
    ("outros", "Outros"),
]
# tPag da NF-e (usado quando o pedido vira nota)
CODIGO_NFE = {"dinheiro": "01", "cheque": "02", "cartao_credito": "03", "cartao_debito": "04", "crediario": "05",
              "boleto": "15", "transferencia": "18", "pix": "17", "outros": "99"}

FORMAS_PADRAO = [("Dinheiro", "dinheiro"), ("PIX", "pix"), ("Cartão de crédito", "cartao_credito"),
                 ("Cartão de débito", "cartao_debito"), ("Boleto", "boleto"), ("Transferência", "transferencia"),
                 ("Cheque", "cheque"), ("Crediário", "crediario")]
# nome → [(dias, percentual)]
CONDICOES_PADRAO = [
    ("À vista", [(0, 100)]),
    ("30 dias", [(30, 100)]),
    ("Entrada + 30 dias", [(0, 50), (30, 50)]),
    ("30/60 dias", [(30, 50), (60, 50)]),
    ("30/60/90 dias", [(30, "33.33"), (60, "33.33"), (90, "33.34")]),
]


class PagamentoErro(ValueError):
    pass


def garantir_formas_padrao(env) -> None:
    """Cria as formas ausentes na empresa ativa sem reativar formas arquivadas."""
    if env.company_id is None:
        return
    # Configurações e PDV podem abrir ao mesmo tempo. A trava é por empresa e transação.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"formas-padrao:{env.company_id}",))
    F = env["pgto.forma"]
    nomes = {f.nome for f in F.search(Filter.eq("company_id", env.company_id), limit=500)}
    novas = [{"nome": n, "tipo": t} for n, t in FORMAS_PADRAO if n not in nomes]
    if novas:
        F.create_batch(novas)


def garantir_padroes(env) -> None:
    """Cria, para a empresa ativa, as formas e condições de uso comum que ainda não existem."""
    if env.company_id is None:
        return
    garantir_formas_padrao(env)
    C = env["pgto.condicao"]
    nomes = {c.nome for c in C.search(Filter.eq("company_id", env.company_id), limit=500)}
    for nome, linhas in CONDICOES_PADRAO:
        if nome not in nomes:
            C.create({"nome": nome, "linha_ids": [{"ordem": i, "dias": d, "percentual": Decimal(str(p))}
                                                  for i, (d, p) in enumerate(linhas, start=1)]})


def resumo(linhas) -> str:
    """Texto curto da condição: ``À vista``, ``30 dias``, ``30/60/90 dias`` ou ``Entrada + 30 dias``."""
    ls = sorted(linhas, key=lambda ln: (ln["ordem"] or 0, ln["dias"] or 0))
    if not ls:
        return "—"
    if len(ls) == 1:
        d = ls[0]["dias"] or 0
        return "À vista" if d == 0 else f"{d} dias"
    dias = [ln["dias"] or 0 for ln in ls]
    if dias[0] == 0:
        return "Entrada + " + "/".join(str(d) for d in dias[1:]) + " dias"
    return "/".join(str(d) for d in dias) + " dias"


def gerar_parcelas(env, condicao_id, total, data_base: dt.date) -> list[dict]:
    """Parcelas da condição: ``[{numero, vencimento, valor}]`` somando exatamente ``total``."""
    total = Decimal(str(total or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    linhas = list(env["pgto.condicao_linha"].search(Filter.eq("condicao_id", condicao_id), order="ordem, dias"))
    if not linhas:
        raise PagamentoErro("A condição de pagamento não tem parcelas.")
    out, acumulado = [], Decimal("0")
    for i, ln in enumerate(linhas, start=1):
        if i == len(linhas):
            valor = total - acumulado
        else:
            valor = (total * Decimal(str(ln.percentual)) / Decimal("100")).quantize(Decimal("0.01"), ROUND_HALF_UP)
        acumulado += valor
        out.append({"numero": i, "vencimento": data_base + dt.timedelta(days=int(ln.dias or 0)), "valor": valor})
    return out
