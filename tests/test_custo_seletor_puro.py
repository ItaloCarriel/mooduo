from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm.domain import Raw
from mooduo.web import custo_seletor_lab as C


def _classe():
    return SimpleNamespace(_name="core.produto", _fields={
        n: SimpleNamespace(custom=n == "x_valor", compute=False, column=True)
        for n in ("id", "nome", "sku", "gtin", "valor_compra", "custo_varejo", "preco_base", "x_valor", "marca_id")
    })


def test_preco_selecionado_so_aceita_contrato_positivo(monkeypatch):
    cls = _classe()
    monkeypatch.setattr(C, "leitura_custo_seletor_no_lab", lambda e: False)
    C.validar_preco(None, cls, "preco_base")
    with pytest.raises(AccessError):
        C.validar_preco(None, cls, "valor_compra")
    monkeypatch.setattr(C, "leitura_custo_seletor_no_lab", lambda e: True)
    C.validar_preco(None, cls, "valor_compra")
    for campo in ("custo_varejo", "x_valor", "nome", "inexistente"):
        with pytest.raises(AccessError):
            C.validar_preco(None, cls, campo)


def test_dominio_e_faceta_nao_leem_custo_indireto():
    cls = _classe()
    C.validar_dominio(cls, Filter.and_(Filter.eq("nome", "ficticio"), Filter.not_(Filter.eq("sku", "s"))))
    C.validar_facetas(cls, ["sku:s"])
    C.validar_sub(cls, "marca_id")
    with pytest.raises(AccessError):
        C.validar_sub(cls, "x_valor")
    for dom in (Filter.eq("valor_compra", 5), Filter.not_(Filter.eq("x_valor", 2)),
                Filter.or_(Filter.eq("nome", "x"), Filter.eq("custo_varejo", 5)), Raw("true")):
        with pytest.raises(AccessError):
            C.validar_dominio(cls, dom)
    with pytest.raises(AccessError):
        C.validar_facetas(cls, ["valor_compra:12"])


def test_dado_economico_da_origem_nao_e_transferido_por_compartilhamento():
    e = SimpleNamespace(company_id="A")
    assert C.custo_da_origem_ativa(e, {"company_id": "A"})
    assert not C.custo_da_origem_ativa(e, {"company_id": "B"})
    assert not C.custo_da_origem_ativa(e, {"company_id": None})
