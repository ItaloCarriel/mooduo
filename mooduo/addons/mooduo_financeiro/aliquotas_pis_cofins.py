"""Alíquota básica de PIS e COFINS por regime e por data, lida de ``data/aliquotas_pis_cofins.csv``.

A tabela é versionada no repositório: uma alíquota nova entra como linha nova com início de vigência, e a antiga
ganha fim de vigência. Nada de constante espalhada no código. Simples e MEI não têm linha (recolhem no DAS).
"""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).with_name("data") / "aliquotas_pis_cofins.csv"


class AliquotaAusente(LookupError):
    """Não há alíquota na tabela para o regime, o tributo e a data pedidos."""


def _dia(texto: str) -> date | None:
    texto = (texto or "").strip()
    return date.fromisoformat(texto) if texto else None


@lru_cache(maxsize=1)
def _linhas() -> tuple[tuple[str, str, Decimal, date, date | None], ...]:
    with ARQUIVO.open(encoding="utf-8", newline="") as f:
        return tuple(
            (r["regime"].strip(), r["tributo"].strip(), Decimal(r["aliquota"].strip()),
             _dia(r["vigencia_inicio"]) or date.min, _dia(r["vigencia_fim"]))
            for r in csv.DictReader(f))


def aliquota(regime: str, tributo: str, dia: date | None = None) -> Decimal:
    """Alíquota (%) de ``tributo`` ('pis' ou 'cofins') no ``regime`` ('presumido' ou 'real') vigente em ``dia``."""
    dia = dia or date.today()
    for reg, trib, valor, ini, fim in _linhas():
        if reg == regime and trib == tributo and ini <= dia and (fim is None or dia <= fim):
            return valor
    raise AliquotaAusente(f"Sem alíquota de {tributo.upper()} para o regime {regime} em {dia:%d/%m/%Y} na tabela de vigência.")


def par(regime: str, dia: date | None = None) -> tuple[Decimal, Decimal]:
    """(PIS %, COFINS %) do regime na data."""
    return aliquota(regime, "pis", dia), aliquota(regime, "cofins", dia)
