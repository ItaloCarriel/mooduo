from decimal import Decimal as D

import pytest

from mooduo.orm.desconto_item_lab import autorizar


def test_aumento_exige_direito_ativo():
    assert autorizar(0, D("0.001"), 0, 0, False, True, True)
    for ativa, direito in [(False, True), (True, False), (False, False)]:
        with pytest.raises(PermissionError, match="aumentar"):
            autorizar(0, 5, 0, 0, False, ativa, direito)


def test_manter_reduzir_sem_nova_concessao():
    assert not autorizar(10, 10, 10, 10, False, True, False)
    assert not autorizar(10, 5, 10, 10, False, True, False)
    assert not autorizar(0, 0, 0, 0, True, True, False)


@pytest.mark.parametrize("d", [(5, 0, 0, 0), (0, 5, 0, 0), (0, 0, 5, 0), (0, 0, 0, 5)])
def test_reparenting_com_desconto_recusado_mesmo_com_direito(d):
    with pytest.raises(PermissionError, match="transferir"):
        autorizar(*d, True, True, True)
