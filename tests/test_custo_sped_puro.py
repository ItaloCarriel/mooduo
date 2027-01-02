"""Projeção de SPED: classes reais, sem geração de arquivo ou conexão externa."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_escrituracao import models as M
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.domain import Raw


@pytest.mark.parametrize(("cls", "segredos"), [
    (M.Geracao, ("txt", "sha256", "hash_anterior", "relatorio", "resumo", "usuario_id", "guia")),
    (M.Registro, ("linha", "campos", "geracao_id")),
    (M.Contabilista, ("nome", "cpf", "crc", "email", "fone", "cnpj", "logradouro", "cep")),
])
def test_projecao_sped_somente_metadados(cls, segredos):
    a, b, x, y = (uuid4() for _ in range(4))
    assert cls._name in E.MODELOS_ESCRITURACAO
    rows = [
        {"id": x, "company_id": a, **dict.fromkeys(segredos, "QA-segredo")},
        {"id": y, "company_id": b, **dict.fromkeys(segredos, "QA-segredo")},
    ]
    model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                            env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert E.projetar(model) == [{"id": x, "company_id": a}]
    for campo in segredos:
        assert campo in cls._fields
        assert E._requisitos(model, campo) is None
        with pytest.raises(AccessError):
            E.escopar(model, Filter.eq(campo, "QA-segredo"))
        with pytest.raises(AccessError):
            E.escopar(model, Filter.TRUE, order=campo)
        with pytest.raises(AccessError):
            E.escopar(model, Filter.TRUE, soma=campo)
    with pytest.raises(AccessError):
        E.escopar(model, Raw("TRUE"))
    assert rows[0][segredos[0]] == "QA-segredo"


def test_registro_escopo_geracao_e_empresa(monkeypatch):
    a, p = uuid4(), uuid4()
    chamadas = []
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, name: chamadas.append(name) or [p])
    model = SimpleNamespace(_name=M.Registro._name, _fields=M.Registro._fields,
                            env=SimpleNamespace(company_id=a))
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.eq("company_id", a), Filter.in_("geracao_id", [p]))
    assert chamadas == ["escrituracao.geracao"]
