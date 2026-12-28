"""Metadados de documentos emitidos: classes reais e vínculo sem FK."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_fiscal_br import models as M
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.domain import Raw


@pytest.mark.parametrize(("cls", "sigilos"), [
    (M.Emitido, ("chave", "chave_acesso", "xml_assinado", "xml_autorizado", "motivo", "protocolo", "origem_id")),
    (M.Evento, ("chave", "xml", "motivo", "protocolo", "tp_evento")),
    (M.Tentativa, ("chave", "motivo", "etapa")),
    (M.FilaNfce, ("chave", "emitido_id", "normal_emitido_id", "recibo", "ultimo_erro",
                  "cancelar_justificativa", "cancelar_pedido_por")),
])
def test_fiscais_projecao_negada_a_dados_brutos(cls, sigilos):
    a, b, x, y = (uuid4() for _ in range(4))
    rows = [
        {"id": x, "company_id": a, **dict.fromkeys(sigilos, "QA-segredo")},
        {"id": y, "company_id": b, **dict.fromkeys(sigilos, "QA-segredo")},
    ]
    model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                            env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert cls._name in E.MODELOS_FISCAL_EMITIDO
    assert E.projetar(model) == [{"id": x, "company_id": a}]
    for campo in sigilos:
        assert campo in cls._fields
        for kwargs in ({}, {"order": campo}, {"soma": campo}):
            with pytest.raises(AccessError, match=E.MENSAGEM_FISCAL_EMITIDO):
                E.escopar(model, Filter.eq(campo, None) if not kwargs else Filter.TRUE, **kwargs)
    with pytest.raises(AccessError):
        E.escopar(model, Raw("TRUE"))


def test_evento_vincula_somente_tipo_chave_exata_e_empresa():
    a, b = uuid4(), uuid4()
    rows = [
        {"company_id": a, "documento": "nfce", "chave": "QA-1", "chave_acesso": "alias"},
        {"company_id": b, "documento": "nfe", "chave": "QA-2"},
    ]
    env = type("Env", (), {"company_id": a, "__getitem__": lambda self, name: SimpleNamespace(
        _select=lambda *args: rows)})()
    model = SimpleNamespace(_name=M.Evento._name, _fields=M.Evento._fields, env=env)
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.eq("company_id", a),
        Filter.and_(Filter.eq("documento", "nfce"), Filter.in_("chave", ["QA-1"])),
    )
    rows.clear()
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.eq("company_id", a), Filter.in_("id", ()),
    )


def test_fila_pais_obrigatorio_e_opcional(monkeypatch):
    a, rid = uuid4(), uuid4()
    chamadas = []
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, name: chamadas.append(name) or [rid])
    model = SimpleNamespace(_name=M.FilaNfce._name, _fields=M.FilaNfce._fields,
                            env=SimpleNamespace(company_id=a))
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.and_(Filter.eq("company_id", a), Filter.in_("emitido_id", [rid])),
        Filter.or_(Filter.is_null("normal_emitido_id"), Filter.in_("normal_emitido_id", [rid])),
    )
    assert chamadas == ["fiscal.emitido", "fiscal.emitido"]
