"""Pré-verificação experimental de metadados: falha fechada."""
import pytest

from mooduo.ddl_estado import _SEQUENCIAS, _TABELAS, _inventario, _verificar_sessao
from mooduo.ddl_intencao import IntencaoErro


class Conn:
    def __init__(self, *respostas):
        self.respostas = iter(respostas)

    def execute(self, q, params=()):
        assert q.strip().startswith("SELECT")
        self.resposta = next(self.respostas)
        return self

    def fetchone(self):
        return self.resposta

    def fetchall(self):
        return self.resposta


def sessao():
    return ["lab", "dono", "dono", "dono", ["pg_catalog", "public"], "origin", *([False] * 5)]


def runtime():
    return [True, *([False] * 9)]


def inventario():
    return [(t, k, "dono", False, False) for ts, k in ((_TABELAS, "r"), (_SEQUENCIAS, "S")) for t in sorted(ts)]


def test_preflight_le_metadados():
    _verificar_sessao(Conn(sessao(), runtime()), banco="lab", dono="dono", erp="erp")
    _inventario(Conn(inventario()), dono="dono", erp="erp")


@pytest.mark.parametrize("i,valor", [
    (0, "outro"), (1, "erp"), (2, "erp"), (3, "erp"),
    (4, ["pg_catalog", "public", "outro"]), (5, "replica"),
    *[(i, True) for i in range(6, 11)],
])
def test_recusa_sessao_incompativel(i, valor):
    s = sessao()
    s[i] = valor
    with pytest.raises(IntencaoErro, match="Conexão"):
        _verificar_sessao(Conn(s, runtime()), banco="lab", dono="dono", erp="erp")


@pytest.mark.parametrize("i", range(10))
def test_recusa_papel_comum_privilegiado(i):
    r = runtime()
    r[i] = not r[i]
    with pytest.raises(IntencaoErro, match="segregado"):
        _verificar_sessao(Conn(sessao(), r), banco="lab", dono="dono", erp="erp")


@pytest.mark.parametrize("i,valor", [(2, "erp"), (3, True), (4, True)])
def test_recusa_metadado_gravavel_ou_parcial(i, valor):
    linhas = inventario()
    t = list(linhas[0])
    t[i] = valor
    linhas[0] = t
    with pytest.raises(IntencaoErro, match="protegidos"):
        _inventario(Conn(linhas), dono="dono", erp="erp")


def test_recusa_inventario_incompleto_ou_inesperado():
    for linhas in (inventario()[:-1], inventario() + [("studio_novo", "r", "dono", False, False)]):
        with pytest.raises(IntencaoErro, match="Inventário"):
            _inventario(Conn(linhas), dono="dono", erp="erp")
