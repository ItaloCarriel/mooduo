"""Fronteiras puras; a ACL original e transação real são verificadas no PG."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError
from mooduo.orm import diario_lab as D


class Modelo:
    _name = "fin.diario"

    def __init__(self, *, tecnico=False):
        self.ids = [uuid4()]
        self.empresa = uuid4()
        self.linhas = [(self.ids[0],)]
        self.env = SimpleNamespace(
            user_id=None if tecnico else uuid4(), company_id=self.empresa, company_ids=[self.empresa],
            acesso=SimpleNamespace(_sistema=0), conn=SimpleNamespace(execute=self.execute),
        )

    def execute(self, sql, _params):
        assert "SELECT id FROM fin_diario" in sql
        return SimpleNamespace(fetchall=lambda: self.linhas)

    def write(self, vals):
        D.validar_mutacao(self, vals, "write", "alterado")
        D.validar_mutacao(self, vals, "write", "alterado")
        return self


def test_humano_somente_nome_e_empresa(monkeypatch):
    m = Modelo()
    monkeypatch.setattr(D, "renomear_diario_no_lab", lambda env: False)
    with pytest.raises(AccessError):
        m.write({"nome": "QA"})
    monkeypatch.setattr(D, "renomear_diario_no_lab", lambda env: True)
    for vals, perm, acao in (
        ({"codigo": "QA"}, "write", "alterado"), ({}, "write", "alterado"),
        ({"nome": "QA", "company_id": m.empresa}, "write", "alterado"),
        ({"nome": "QA"}, "write", "reenviado"), ({"nome": "QA"}, "unlink", "arquivado"),
    ):
        with pytest.raises(AccessError):
            D.validar_mutacao(m, vals, perm, acao)
    m.env.acesso._sistema = 1
    with pytest.raises(AccessError):
        m.write({"nome": "QA"})
    m.env.acesso._sistema = 0
    assert m.write({"nome": "QA"}) is m
    with pytest.raises(ValueError, match="Preencha o nome"):
        m.write({"nome": " "})
    m.ids.append(uuid4())
    with pytest.raises(AccessError):
        m.write({"nome": "QA"})


def test_republicacao_escopo_expira_e_nao_autoriza_campos(monkeypatch):
    m = Modelo(tecnico=True)
    monkeypatch.setattr(D, "modo_lab", lambda conn: True)
    with pytest.raises(AccessError):
        m.write({})
    original = m.write

    def verificar(vals):
        outro = Modelo(tecnico=True)
        with pytest.raises(AccessError):
            outro.write({})
        with pytest.raises(AccessError):
            original({"nome": "QA não autorizado"})
        return original(vals)

    m.write = verificar
    assert D.republicar_legado(m) is m
    with pytest.raises(AccessError):
        original({})
    m.linhas = []  # o diário foi reemitido, não tem mais HLC vazio
    with pytest.raises(AccessError):
        D.republicar_legado(m)
    with pytest.raises(AccessError):
        original({})
    with pytest.raises(AccessError):
        D.republicar_legado(Modelo())


def test_republicacao_fora_do_lab_mantem_comportamento(monkeypatch):
    m = Modelo(tecnico=True)
    monkeypatch.setattr(D, "modo_lab", lambda conn: False)
    chamado = []
    m.write = lambda vals: chamado.append(vals)
    D.republicar_legado(m)
    assert chamado == [{}]
