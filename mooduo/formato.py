"""Formatos de texto para as mensagens ao usuário (pt-BR)."""

from __future__ import annotations

from decimal import Decimal


def reais(valor) -> str:
    """R$ 1.234,50: valor em reais (vírgula nos centavos, ponto no milhar) para frases e narrações."""
    return "R$ " + f"{Decimal(str(valor or 0)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
