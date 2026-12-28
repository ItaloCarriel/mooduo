"""Tarifas de frete: não serializar valores ou contratante sem revisão."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_frete import models as M
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E


@pytest.mark.parametrize(("cls", "sigilos"), [
    (M.Tabela, ("nome", "contratante_id", "observacao", "linha_ids")),
    (M.TabelaLinha, ("valor_fixo", "valor_kg", "valor_km", "minimo", "origem_cidade_id", "destino_cidade_id")),
])
def test_tarifas_projecao_sem_valor(cls, sigilos):
    a, b, x, y = (uuid4() for _ in range(4))
    rows = [
        {"id": x, "company_id": a, **dict.fromkeys(sigilos, "QA-restrito")},
        {"id": y, "company_id": b, **dict.fromkeys(sigilos, "QA-restrito")},
    ]
    model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                            env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert cls._name in E.MODELOS_TARIFAS_FRETE
    assert E.projetar(model) == [{"id": x, "company_id": a}]
    for campo in sigilos:
        assert campo in cls._fields
        for kwargs in ({}, {"order": campo}, {"soma": campo}):
            with pytest.raises(AccessError, match=E.MENSAGEM_FRETE):
                E.escopar(model, Filter.eq(campo, None) if not kwargs else Filter.TRUE, **kwargs)


def test_contratante_compartilhado_ou_empresa_ativa():
    a, rid = uuid4(), uuid4()
    chamadas = []
    env = type("Env", (), {"company_id": a, "__getitem__": lambda self, model: SimpleNamespace(
        _select=lambda *args: chamadas.append((model, *args)) or [{"id": rid}])})()
    model = SimpleNamespace(_name=M.Tabela._name, _fields=M.Tabela._fields, env=env)
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.eq("company_id", a),
        Filter.or_(Filter.is_null("contratante_id"), Filter.in_("contratante_id", [rid])),
    )
    assert chamadas == [("core.parceiro", Filter.or_(Filter.eq("company_id", a),
                                                     Filter.is_null("company_id")), "id", 5001, None)]
