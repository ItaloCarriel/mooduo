"""Helper visual do laboratório: nunca serializar rótulo ou grade econômica bruta."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.web.renderer import GridHelper, ViewHelper


class Conn:
    def execute(self, sql):
        assert sql == "SELECT current_database()"
        return SimpleNamespace(fetchone=lambda: ("mooduo_test",))


class Env:
    conn = Conn()

    def __contains__(self, _model):
        pytest.fail("Não deve carregar modelo em revisão.")

    def __getitem__(self, _model):
        pytest.fail("Não deve consultar o registro em revisão.")


@pytest.mark.parametrize("modelo", ["fin.movimento", "fiscal.emitido", "frete.tabela", "frete.vale_pedagio", "fin.analitica"])
def test_renderizador_nao_expoe_rotulos_opcoes_ou_grades(monkeypatch, modelo):
    rid = uuid4()
    campo = SimpleNamespace(comodel=modelo)
    cls = SimpleNamespace(_fields={"doc_id": campo})
    helper = ViewHelper(Env(), cls, names={}, active_company="QA")
    helper._opts["doc_id"] = [(rid, "QA-segredo")]
    helper._labels[(modelo, rid)] = "QA-segredo"
    grid = object.__new__(GridHelper)
    grid.R = helper
    grid.child = cls
    grid.field = campo
    grid._opts = {"doc_id": [(rid, "QA-segredo")], "db:doc_id": [("QA", "QA-segredo")]}
    grid._lines = [{"valor": 99}]
    col = {"name": "doc_id", "options_from": modelo}
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    assert helper.ref_label(modelo, rid) == "(em revisão)"
    assert helper.ref_cor(modelo, rid) is None
    assert helper.options("doc_id") == []
    assert helper.options_grouped("doc_id", "nome") == []
    assert grid.options(col) == []
    assert grid.db_options(col) == []
    assert grid.lines() == []
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    assert helper.ref_label(modelo, rid) == "QA-segredo"
    assert helper.options("doc_id") == [(rid, "QA-segredo")]
    assert grid.options(col) == [(rid, "QA-segredo")]
    assert grid.db_options(col) == [("QA", "QA-segredo")]
    assert grid.lines() == [{"valor": 99}]


def test_renderizador_preserva_rotulo_de_cadastro_comum_no_laboratorio(monkeypatch):
    class CadastroEnv(Env):
        def __contains__(self, model):
            return model == "core.parceiro"

        def __getitem__(self, model):
            assert model == "core.parceiro"
            return SimpleNamespace(browse=lambda _ids: SimpleNamespace(display_name="QA cliente"))

    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    helper = ViewHelper(CadastroEnv(), None, names={}, active_company="QA")
    assert helper.ref_label("core.parceiro", uuid4()) == "QA cliente"



@pytest.mark.parametrize("lab", [False, True])
@pytest.mark.parametrize(("modelo_origem", "fantasia", "esperado"), [
    ("core.user", "QA fantasia", "QA fantasia"),
    ("core.user", " ", "QA razão social"),
    ("core.parceiro", "QA fantasia", "QA rótulo cadastral"),
    (None, "QA fantasia", "QA rótulo cadastral"),
])
def test_renderizador_rotulo_curto_apenas_empresa_no_usuario(monkeypatch, lab, modelo_origem, fantasia, esperado):
    class EmpresaEnv(Env):
        def __contains__(self, model):
            return model == "core.company"

        def __getitem__(self, model):
            assert model == "core.company"
            empresa = SimpleNamespace(nome_fantasia=fantasia, razao_social="QA razão social",
                                      display_name="QA rótulo cadastral")
            return SimpleNamespace(browse=lambda _ids: empresa)

    if lab:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    else:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    cls = SimpleNamespace(_name=modelo_origem) if modelo_origem else None
    helper = ViewHelper(EmpresaEnv(), cls, names={}, active_company="QA")
    assert helper.ref_label("core.company", uuid4()) == esperado
