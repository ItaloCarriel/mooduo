"""A pré-verificação é somente leitura e falha fechada em metadado divergente."""
import pytest

from mooduo.db_papeis import PapeisErro, verificar_executor_brinde


def _sessao():
    return ["erp", "erp", *([False] * 10), "origin", ["pg_catalog", "public"]]


def _tabelas():
    return [("fiscal_brinde_numero", "dono", True, True, False),
            ("fiscal_emitido", "dono", True, True, False)]


def _guardas():
    return [("fiscal_brinde_numero", "fiscal_brinde_numero_proteger", "O",
             "fiscal_brinde_numero_guard", "dono", False),
            ("fiscal_emitido", "fiscal_emitido_guard_brinde_numero", "O",
             "fiscal_emitido_guard_brinde_numero", "dono", False)]


class Conn:
    def __init__(self, *, sessao=None, tabelas=None, grava=False, guardas=None):
        self.respostas = iter([_sessao() if sessao is None else sessao,
                               _tabelas() if tabelas is None else tabelas,
                               (grava,), _guardas() if guardas is None else guardas])
        self.sql = []

    def execute(self, comando, params=()):
        assert comando.strip().startswith("SELECT")
        self.sql.append((comando, params))
        self.resposta = next(self.respostas)
        return self

    def fetchone(self):
        return self.resposta

    def fetchall(self):
        return self.resposta


def test_preflight_consulta_sem_alterar():
    c = Conn()
    verificar_executor_brinde(c, proprietario="dono", executor="erp")
    assert len(c.sql) == 4


@pytest.mark.parametrize("indice", range(2, 12))
def test_preflight_recusa_cada_privilegio(indice):
    s = _sessao()
    s[indice] = True
    with pytest.raises(PapeisErro, match="incompatíveis"):
        verificar_executor_brinde(Conn(sessao=s), proprietario="dono", executor="erp")


@pytest.mark.parametrize("mudanca", [
    {0: "dono"}, {1: "dono"}, {12: "replica"}, {13: ["public", "pg_catalog"]},
    {13: ["pg_catalog", "public", "outro"]},
])
def test_preflight_identidade_e_resolucao(mudanca):
    s = _sessao()
    for i, v in mudanca.items():
        s[i] = v
    with pytest.raises(PapeisErro):
        verificar_executor_brinde(Conn(sessao=s), proprietario="dono", executor="erp")


@pytest.mark.parametrize("kwargs", [
    {"tabelas": []}, {"tabelas": [("fiscal_brinde_numero", "erp", True, True, False), _tabelas()[1]]},
    {"tabelas": [("fiscal_brinde_numero", "dono", True, False, False), _tabelas()[1]]},
    {"grava": True}, {"guardas": []},
    {"guardas": [("fiscal_brinde_numero", "fiscal_brinde_numero_proteger", "D",
                  "fiscal_brinde_numero_guard", "dono", False), _guardas()[1]]},
])
def test_preflight_guarda_ou_propriedade_divergente(kwargs):
    with pytest.raises(PapeisErro):
        verificar_executor_brinde(Conn(**kwargs), proprietario="dono", executor="erp")
