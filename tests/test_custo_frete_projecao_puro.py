"""Projeção de frete: apenas metadados e pais autorizados."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_frete import models as M
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.domain import Raw


@pytest.mark.parametrize(("cls", "sigilos"), [
    (M.Viagem, ("nome", "mdfe_chave", "mdfe_protocolo", "ciot", "pix", "valor_frete", "valor_carga")),
    (M.ViagemDoc, ("chave", "valor", "peso", "emitido_id")),
    (M.Conhecimento, ("nome", "cte_chave", "cte_protocolo", "valor_frete", "pedagio", "carga_valor")),
    (M.ConhecimentoDoc, ("chave", "valor", "peso", "emitido_id")),
    (M.ValePedagio, ("valor_estimado", "valor_comprado", "numero", "fornecedor_cnpj", "erro")),
])
def test_frete_metadados_e_filtros(cls, sigilos):
    a, b, x, y = (uuid4() for _ in range(4))
    rows = [
        {"id": x, "company_id": a, **dict.fromkeys(sigilos, "QA-segredo")},
        {"id": y, "company_id": b, **dict.fromkeys(sigilos, "QA-segredo")},
    ]
    model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                            env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert cls._name in E.MODELOS_FRETE
    assert E.projetar(model) == [{"id": x, "company_id": a}]
    for campo in sigilos:
        assert campo in cls._fields
        for kwargs in ({}, {"order": campo}, {"soma": campo}):
            with pytest.raises(AccessError, match=E.MENSAGEM_FRETE):
                E.escopar(model, Filter.eq(campo, None) if not kwargs else Filter.TRUE, **kwargs)
    with pytest.raises(AccessError):
        E.escopar(model, Raw("TRUE"))


def test_frete_doc_pai_obrigatorio_e_emitido_opcional(monkeypatch):
    a, rid = uuid4(), uuid4()
    chamadas = []
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, name: chamadas.append(name) or [rid])
    model = SimpleNamespace(_name=M.ViagemDoc._name, _fields=M.ViagemDoc._fields,
                            env=SimpleNamespace(company_id=a))
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.and_(Filter.eq("company_id", a), Filter.in_("viagem_id", [rid])),
        Filter.or_(Filter.is_null("emitido_id"), Filter.in_("emitido_id", [rid])),
    )
    assert chamadas == ["frete.viagem", "fiscal.emitido"]


def test_rastreio_preserva_filtro_veiculo_vinculado_sem_projecao():
    a, rid = uuid4(), uuid4()
    model = SimpleNamespace(_name=M.Viagem._name, _fields=M.Viagem._fields,
                            env=SimpleNamespace(company_id=a), ids=[rid],
                            _select=lambda *args: [{"id": rid, "company_id": a, "veiculo_id": rid}])
    dom = Filter.and_(Filter.eq("veiculo_id", rid), Filter.eq("estado", "emitida"))
    assert E.escopar(model, dom, order="id desc") == Filter.and_(dom, Filter.eq("company_id", a))
    assert E.projetar(model) == [{"id": rid, "company_id": a}]
