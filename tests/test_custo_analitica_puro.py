"""Conta analítica: nome composto não é metadado público."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_fatura.models import Analitica
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E


def test_analitica_projecao_sem_nome_ou_venda():
    a, b, x, y = (uuid4() for _ in range(4))
    rows = [{"id": x, "company_id": a, "nome": "ET900001 - QA cliente", "venda_id": y, "ativo": True},
            {"id": y, "company_id": b, "nome": "QA outro", "ativo": True}]
    m = SimpleNamespace(_name=Analitica._name, _fields=Analitica._fields, ids=[x, y],
                        env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert E.projetar(m) == [{"id": x, "company_id": a, "ativo": True}]
    for campo in ("nome", "venda_id"):
        for kwargs in ({}, {"order": campo}, {"soma": campo}):
            with pytest.raises(AccessError):
                E.escopar(m, Filter.eq(campo, None) if not kwargs else Filter.TRUE, **kwargs)


def test_analitica_exige_venda_legivel_quando_vinculada(monkeypatch):
    a, rid = uuid4(), uuid4()
    chamadas = []
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, model: chamadas.append(model) or [rid])
    model = SimpleNamespace(_name=Analitica._name, _fields=Analitica._fields,
                            env=SimpleNamespace(company_id=a))
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.eq("company_id", a),
        Filter.or_(Filter.is_null("venda_id"), Filter.in_("venda_id", [rid])),
    )
    assert chamadas == ["venda.pedido"]
