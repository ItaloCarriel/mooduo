"""Direito humano granular, sem confundir autoridade automática."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError
from mooduo.orm import regra_contabil_lab as R


def test_semente_restrita_e_expira(monkeypatch):
    a, rid = uuid4(), uuid4()
    env = SimpleNamespace(conn=SimpleNamespace(execute=lambda *a: SimpleNamespace(fetchall=lambda: [(rid,)])),
                          user_id=uuid4(), company_id=a, acesso=SimpleNamespace(_sistema=1))
    model = SimpleNamespace(env=env, ids=[rid])
    monkeypatch.setattr(R, "modo_lab", lambda conn: True)
    monkeypatch.setattr(R, "ajustar_regra_contabil_no_lab", lambda env: True)
    with pytest.raises(AccessError):
        R.validar_criacao(model, [{"company_id": a}])
    with pytest.raises(AccessError):
        R.validar_mutacao(model, {"justificativa": "QA"}, "write")
    with R.semente(env):
        R.validar_criacao(model, [{"company_id": a}])
        R.validar_mutacao(model, {"lancamento": "automatico"}, "write")
        with pytest.raises(AccessError):
            R.validar_mutacao(model, {"justificativa": "QA"}, "write")
        with pytest.raises(AccessError):
            R.validar_criacao(model, [{"company_id": a, "shared": True}])
    with pytest.raises(AccessError):
        R.validar_criacao(model, [{"company_id": a}])


def test_direito_nao_autoriza_alteracao_estrutural_nem_outra_empresa(monkeypatch):
    a, rid = uuid4(), uuid4()
    env = SimpleNamespace(conn=SimpleNamespace(execute=lambda *a: SimpleNamespace(fetchall=lambda: [(rid,)])),
                          user_id=uuid4(), company_id=a, acesso=SimpleNamespace(_sistema=0))
    model = SimpleNamespace(env=env, ids=[rid])
    monkeypatch.setattr(R, "ajustar_regra_contabil_no_lab", lambda env: True)
    R.validar_mutacao(model, {"justificativa": "QA"}, "write")
    for vals, perm in [({"company_id": a}, "write"), ({"regime": "todos"}, "write"), ({}, "unlink")]:
        with pytest.raises(AccessError):
            R.validar_mutacao(model, vals, perm)
    model.ids = [uuid4()]
    with pytest.raises(AccessError):
        R.validar_mutacao(model, {"justificativa": "QA"}, "write")

def test_dominio_de_contas_na_empresa_ativa():
    from mooduo.orm.domain import compile_domain

    a = uuid4()
    tipos = {"company_id": "uuid", "deleted_at": "timestamptz", "obsoleta": "boolean"}
    sql, params = compile_domain(R.dominio_contas(SimpleNamespace(company_id=a)), tipos)
    assert "company_id" in sql and "IS NULL" in sql and "deleted_at" in sql and "obsoleta" in sql
    assert params == [a, False]
    negado, params = compile_domain(R.dominio_contas(SimpleNamespace(company_id=None)), tipos)
    assert "NOT" in negado and not params
