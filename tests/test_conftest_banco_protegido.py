"""A trava do banco de teste recusa nomes que apontem para os bancos principais.

As funções testadas não abrem conexão; o banco que a sessão usa é só o de teste (fixture autouse do conftest).
"""

import pytest

from tests import _banco_teste
from tests._banco_teste import nome_banco_teste, validar_nome_banco_teste


@pytest.mark.parametrize("nome", ["mooduo", "mooduo_cloud", "producao", "", "teste_mooduo_test", "mooduo_test_" + "x" * 46])
def test_recusa_nome_que_nao_e_de_teste(monkeypatch, nome):
    monkeypatch.setenv("MOODUO_TEST_DB_NAME", nome)
    with pytest.raises(RuntimeError, match="recusado"):
        nome_banco_teste()


def test_recusa_banco_principal_mesmo_com_prefixo(monkeypatch):
    monkeypatch.setattr(_banco_teste, "BANCOS_PROTEGIDOS", _banco_teste.BANCOS_PROTEGIDOS | {"mooduo_test_prod"})
    with pytest.raises(RuntimeError, match="recusado"):
        validar_nome_banco_teste("mooduo_test_prod")


@pytest.mark.parametrize("nome", ["mooduo_test", "mooduo_test_claude", "mooduo_test_ambiente_seguro"])
def test_aceita_nomes_mooduo_test(monkeypatch, nome):
    monkeypatch.setenv("MOODUO_TEST_DB_NAME", nome)
    assert nome_banco_teste() == nome
