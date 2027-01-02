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
    actor._write_vals_impl = lambda vals, **kw: Model._write_vals_impl(actor, vals, **kw)
    with pytest.raises(ValueError, match="campo"):
        Model._write_vals(actor, {"inexistente": 1})


def test_preflight_usa_regra_de_mutacao_e_rejeita_lote_parcial():
    from uuid import uuid4

    from mooduo.orm import Filter

    a, b = uuid4(), uuid4()
    chamadas = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params):
            chamadas.append((query.as_string(), params))

        def fetchall(self):
            return [{"id": a}]

    def regra(perm):
        assert perm == "unlink"
        return Filter.eq("nome", "Permitido")

    actor = SimpleNamespace(_name="fin.grupo_conta", _table="fin_grupo_conta", ids=[a, b],
                            _regra_final=regra, _column_types=lambda: {"id": "uuid", "nome": "text"},
                            env=SimpleNamespace(conn=SimpleNamespace(cursor=lambda **kw: Cursor())))
    with pytest.raises(AccessError, match="arquivamento"):
        Model._travar_regra_mutacao_lab(actor, "unlink")
    query, params = chamadas[0]
    assert "SELECT t.id" in query and "FOR UPDATE OF t" in query
    assert "Permitido" in params
    assert any(isinstance(v, (list, tuple)) and set(v) == {a, b} for v in params)
