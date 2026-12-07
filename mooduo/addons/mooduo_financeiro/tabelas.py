"""Tipos da conta, como em account.account no Odoo 18.

O tipo define o grupo interno (ativo, passivo, patrimônio, receita, despesa
ou fora do balanço) e se o saldo atravessa o exercício.
"""

TIPOS_CONTA = [
    ("asset_receivable", "A receber"),
    ("asset_cash", "Banco e caixa"),
    ("asset_current", "Ativo circulante"),
    ("asset_non_current", "Ativo não circulante"),
    ("asset_prepayments", "Adiantamentos"),
    ("asset_fixed", "Ativo imobilizado"),
    ("liability_payable", "A pagar"),
    ("liability_credit_card", "Cartão de crédito"),
    ("liability_current", "Passivo circulante"),
    ("liability_non_current", "Passivo não circulante"),
    ("equity", "Patrimônio líquido"),
    ("equity_unaffected", "Resultado do exercício"),
    ("income", "Receita"),
    ("income_other", "Outras receitas"),
    ("expense", "Despesas"),
    ("expense_depreciation", "Depreciação"),
    ("expense_direct_cost", "Custo da receita"),
    ("off_balance", "Fora do balanço"),
]

GRUPOS_INTERNOS = [
    ("ativo", "Ativo"),
    ("passivo", "Passivo"),
    ("patrimonio", "Patrimônio líquido"),
    ("receita", "Receita"),
    ("despesa", "Despesa"),
    ("fora", "Fora do balanço"),
]

# O prefixo do tipo (antes do _) cai num destes grupos internos.
_POR_PREFIXO = {
    "asset": "ativo",
    "liability": "passivo",
    "equity": "patrimonio",
    "income": "receita",
    "expense": "despesa",
    "off": "fora",
}


def grupo_interno(tipo: str | None) -> str | None:
    if not tipo:
        return None
    return _POR_PREFIXO.get(tipo.split("_", 1)[0])


def traz_saldo_inicial(tipo: str | None) -> bool:
    """Ativo, passivo, patrimônio e compensação levam o saldo para o ano seguinte. Receita e despesa zeram.

    Como no Odoo 19 (``include_initial_balance``): só receita e despesa começam zeradas; a conta de
    compensação (``off_balance``) traz o saldo (plano contábil, seção 2.3).
    """
    return grupo_interno(tipo) in {"ativo", "passivo", "patrimonio", "fora"}


# A receber e a pagar sempre conciliam (fatura com pagamento).
CONCILIA_SEMPRE = {"asset_receivable", "liability_payable"}
