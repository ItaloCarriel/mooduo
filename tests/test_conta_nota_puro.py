"""Contrato isolado da nota; ACL/lock/gancho reais são cobertos no PG."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, conta_nota_lab as N


class Conta:
    _name = "fin.conta"

    def __init__(self):
        a = uuid4()
        self.ids = [uuid4()]
        self.dados = dict(zip(N._COLUNAS, (a, "QA", "Conta", "asset_current", False, False,
                                          False, "antes", None, "ativo", True, None)))
        self.env = SimpleNamespace(user_id=uuid4(), company_id=a, acesso=SimpleNamespace(_sistema=0),
                                   conn=SimpleNamespace(execute=self.execute))

    def execute(self, query, params):
        assert "company_id=%s" in query
        assert params == (self.ids[0], self.env.company_id)
        return SimpleNamespace(fetchone=lambda: tuple(self.dados[k] for k in N._COLUNAS))


def test_nota_requer_direito_e_nao_aceita_sistema_ou_mistura(monkeypatch):
    c = Conta()
    monkeypatch.setattr(N, "editar_observacao_conta_no_lab", lambda env: False)
    with pytest.raises(AccessError), N.editar(c, {"observacao": "QA"}):
        pytest.fail("não deve iniciar escopo")
    monkeypatch.setattr(N, "editar_observacao_conta_no_lab", lambda env: True)
    for vals in ({"observacao": "QA", "tipo": "expense"}, {"nome": "QA"}, {"observacao": "QA", "company_id": c.env.company_id}):
        with pytest.raises(AccessError), N.editar(c, vals):
            pytest.fail("não deve iniciar escopo")
    c.env.acesso._sistema = 1
    with pytest.raises(AccessError), N.editar(c, {"observacao": "QA"}):
        pytest.fail("não deve elevar sistema")
    c.env.acesso._sistema = 0
    c.env.user_id = None
    with pytest.raises(AccessError), N.editar(c, {"observacao": "QA"}):
        pytest.fail("não deve elevar sessão técnica")


def test_derivacao_igual_ao_registro_e_escopo_expira(monkeypatch):
    c = Conta()
    monkeypatch.setattr(N, "editar_observacao_conta_no_lab", lambda env: True)
    assert not N.precisa_proteger({"grupo_id": None})
    N.validar_saida(c, {"grupo_id": None}, "write", "alterado")
    vals = {"observacao": "QA", "grupo_id": None, "grupo_interno": "ativo",
            "traz_saldo_inicial": True, "conciliavel": False}
    with N.editar(c, {"observacao": "QA"}):
        assert N.precisa_proteger({"grupo_id": None})
        N.validar_saida(c, vals, "write", "alterado")
        for alterado in ({**vals, "grupo_interno": "fora"}, {**vals, "codigo": "injetado"},
                         {**vals, "observacao": "mudada"}, {"grupo_id": None}):
            with pytest.raises(AccessError):
                N.validar_saida(c, alterado, "write", "alterado")
        outro = Conta()
        with pytest.raises(AccessError):
            N.validar_saida(outro, vals, "write", "alterado")
        c.dados["tipo"] = "expense"
        with pytest.raises(AccessError):
            N.validar_saida(c, vals, "write", "alterado")
    assert not N.precisa_proteger({"tipo": "expense"})
    with pytest.raises(AccessError):
        N.validar_saida(c, vals, "write", "alterado")


def test_conta_nao_visivel_e_erro_restaura_contexto(monkeypatch):
    c = Conta()
    monkeypatch.setattr(N, "editar_observacao_conta_no_lab", lambda env: True)
    c.env.conn.execute = lambda *_: SimpleNamespace(fetchone=lambda: None)
    with pytest.raises(AccessError), N.editar(c, {"observacao": "QA"}):
        pytest.fail("conta de outra empresa não deve entrar")
    c.env.conn.execute = c.execute
    with pytest.raises(RuntimeError), N.editar(c, {"observacao": None}):
        raise RuntimeError("erro artificial")
    assert not N.precisa_proteger({"grupo_id": None})
