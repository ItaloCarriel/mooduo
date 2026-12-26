from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_consulta_lab as C
from mooduo.orm.domain import Raw
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM


def _modelo():
    return SimpleNamespace(env=SimpleNamespace(company_id="A"), _fields={
        n: SimpleNamespace(column=True, custom=n == "x_indice")
        for n in ("id", "nome", "preco_base", "valor_compra", "margem_varejo", "x_indice", "company_id")
    })


def test_dominios_nao_revisados_e_agregacao(monkeypatch):
    model = _modelo()
    monkeypatch.setattr(C, "_direitos", lambda e: set())
    comum = Filter.eq("nome", "produto")
    assert C.escopar_consulta(model, comum, order="nome", soma="preco_base") == comum
    for dom in (Filter.not_(Filter.eq("valor_compra", 5)), Raw("true"), Filter.eq("x_indice", 5)):
        with pytest.raises(AccessError):
            C.escopar_consulta(model, dom)
    with pytest.raises(AccessError):
        C.escopar_consulta(model, comum, order="valor_compra desc")
    with pytest.raises(AccessError):
        C.escopar_consulta(model, comum, soma="valor_compra")
    monkeypatch.setattr(C, "_direitos", lambda e: {VER_CUSTO})
    assert C.escopar_consulta(model, comum, soma="valor_compra") == Filter.and_(comum, Filter.eq("company_id", "A"))
    with pytest.raises(AccessError):
        C.escopar_consulta(model, comum, order="margem_varejo")
    monkeypatch.setattr(C, "_direitos", lambda e: {VER_CUSTO, VER_MARGEM})
    assert C.escopar_consulta(model, comum, order="margem_varejo") == Filter.and_(comum, Filter.eq("company_id", "A"))
