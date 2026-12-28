from unittest.mock import Mock

import pytest

from mooduo.modules.presenca import modulo_instalado


@pytest.mark.parametrize("row,esperado", [(None, False), ((1,), True)])
def test_presenca_exige_estado_instalado(row, esperado):
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = row
    assert modulo_instalado(conn, "mooduo_service") is esperado
    conn.execute.assert_called_once_with(
        "SELECT 1 FROM mooduo_module_state WHERE name=%s AND state='installed'",
        ("mooduo_service",),
    )
