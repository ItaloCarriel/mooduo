"""O bloqueio temporário não muda o legado ou autoriza bases reais."""
from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.web import custo_fiscal_emitidos_lab as C


class Conexao:
    def __init__(self, banco):
        self.banco = banco

    def execute(self, sql):
        assert sql == "SELECT current_database()"
        return SimpleNamespace(fetchone=lambda: (self.banco,))


def test_fiscal_sem_flag_nao_abre_sessao(monkeypatch):
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    C.revisao_fiscal(None)
    C.exigir(SimpleNamespace(conn=None))


@pytest.mark.parametrize("banco", ["mooduo_test", "mooduo_test_g2"])
def test_fiscal_em_revisao_bloqueia_banco_descartavel(monkeypatch, banco):
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with pytest.raises(AccessError, match=C.MENSAGEM):
        C.exigir(SimpleNamespace(conn=Conexao(banco)))


def test_fiscal_nao_habilita_laboratorio_em_banco_real(monkeypatch):
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with pytest.raises(AccessError, match="banco de teste isolado"):
        C.exigir(SimpleNamespace(conn=Conexao("mooduo")))
