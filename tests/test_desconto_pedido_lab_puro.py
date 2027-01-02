from decimal import Decimal

import pytest

from mooduo.orm.desconto_pedido_lab import autorizar, percentual


def test_conceder_exige_empresa_e_direito():
    assert autorizar(0, 10, "A", "A", "A", True)
    for origem, destino, ativa, direito in [
        ("A", "A", "A", False), ("B", "B", "A", True),
        ("A", "B", "A", True), ("A", "A", None, True),
    ]:
        with pytest.raises(PermissionError):
            autorizar(0, 10, origem, destino, ativa, direito)


def test_reduzir_e_manter_nao_concede_desconto():
    assert not autorizar(10, 5, "A", "A", "A", False)
    assert not autorizar(10, "10.00", "A", "A", "A", False)
    with pytest.raises(PermissionError):
        autorizar(10, 0, "A", "B", "A", True)


@pytest.mark.parametrize("valor", [None, "", True, "NaN", "Infinity", -1, 101, "ruim"])
def test_percentuais_invalidos(valor):
    with pytest.raises(ValueError):
        percentual(valor)


def test_sem_arredondar_antes_de_autorizar():
    assert percentual("0.00001") == Decimal("0.00001")
    with pytest.raises(PermissionError):
        autorizar(0, "0.00001", "A", "A", "A", False)
