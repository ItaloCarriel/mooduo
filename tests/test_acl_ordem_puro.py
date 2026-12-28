"""A ACL nativa deve preceder efeitos de uma escrita no laboratório."""
from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.orm.model import Model


class Conexao:
    def execute(self, query):
        assert query == "SELECT current_database()"
        return SimpleNamespace(fetchone=lambda: ("mooduo_test_acl_ordem",))


@pytest.mark.parametrize("entrada,acao", [
    ("valores", "write"), ("alterado", "write"), ("arquivado", "unlink"),
])
def test_acl_antes_de_acessar_campos_ou_hooks(monkeypatch, entrada, acao):
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    chamadas = []

    def exigir(model, perm):
        chamadas.append((model, perm))
        raise AccessError("ACL negada")

    actor = SimpleNamespace(_name="fin.grupo_conta", _records=[{}],
                            env=SimpleNamespace(conn=Conexao(), acesso=SimpleNamespace(exigir=exigir)))
    with pytest.raises(AccessError, match="ACL negada"):
        if entrada == "valores":
            Model._write_vals(actor, {"nome": "QA"})
        else:
            Model._do_write(actor, {}, entrada)
    assert chamadas == [("fin.grupo_conta", acao)]


def test_legado_nao_antecipa_acl(monkeypatch):
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    actor = SimpleNamespace(_name="qa.modelo", _fields={}, _records=[{}],
                            env=SimpleNamespace(conn=None))
    with pytest.raises(ValueError, match="campo"):
        Model._write_vals(actor, {"inexistente": 1})
