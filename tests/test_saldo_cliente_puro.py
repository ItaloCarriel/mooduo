"""Não transformar crédito cadastral em permissão de registrar dívida."""
from decimal import Decimal

import pytest

from mooduo.orm.credito_cliente_lab import SALDOS, saldo_canonico, validar_saldos


@pytest.mark.parametrize("campo", SALDOS)
def test_saldo_inalterado_e_tentativa_de_edicao(campo):
    validar_saldos({}, {campo: Decimal("0.00")})
    validar_saldos({campo: Decimal("14.50")}, {campo: "14.5", "nome": "Cliente"})
    with pytest.raises(PermissionError, match="origem financeira"):
        validar_saldos({}, {campo: 1})
    with pytest.raises(PermissionError, match="origem financeira"):
        validar_saldos({campo: Decimal("14.50")}, {campo: 0})
    with pytest.raises(PermissionError, match="origem financeira"):
        validar_saldos({}, {campo: Decimal("0.001")})


@pytest.mark.parametrize("campo", SALDOS)
def test_saldo_impede_transferencia(campo):
    with pytest.raises(PermissionError, match="revisão financeira"):
        validar_saldos({"company_id": "A", campo: Decimal("1")}, {"company_id": None})
    with pytest.raises(PermissionError, match="revisão financeira"):
        validar_saldos({"company_id": "A", campo: Decimal("1")}, {"company_id": "B"})
    validar_saldos({"company_id": "A", campo: Decimal("1")}, {"company_id": "A"})
    validar_saldos({"company_id": "A", campo: Decimal("0")}, {"company_id": "B"})


@pytest.mark.parametrize("valor", [None, "", True, "NaN", "Infinity", "invalido"])
def test_saldo_invalido(valor):
    with pytest.raises(ValueError):
        saldo_canonico(valor)
