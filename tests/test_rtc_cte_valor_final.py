from datetime import date
from decimal import Decimal as D

import pytest

from mooduo.rtc_cte_valor_final import (
    conferir_campos_novos,
    conferir_complementos,
    conferir_total,
)


def total(emissao, ambiente=1, valor="100.00", **kw):
    dados = dict(modelo=57, ambiente=ambiente, emissao=emissao,
                 v_tprest="100.00", v_ibs="0.10", v_cbs="10.40", v_tot_dfe=valor)
    return conferir_total(**(dados | kw))


@pytest.mark.parametrize("emissao", [date(2026, 12, 31), date(2027, 1, 1), date(2027, 2, 28)])
def test_transicao_nao_soma_destaque_producao(emissao):
    r = total(emissao)
    assert r.total_documental == (D("100.00"),)
    assert r.somente_simulacao
    with pytest.raises(ValueError, match="365"):
        total(emissao, valor="110.50")


def test_marco_alteracao_documental():
    assert total(date(2027, 3, 1), valor="110.50").total_documental == (D("110.50"),)
    with pytest.raises(ValueError, match="365"):
        total(date(2027, 3, 1))


@pytest.mark.parametrize("valor", ["100.00", "110.50"])
def test_simulacao_homologacao(valor):
    r = total(date(2027, 2, 8), ambiente=2, valor=valor)
    assert r.total_documental == (D("100.00"), D("110.50"))
    assert r.somente_simulacao


def test_tributos_zero_explicitos():
    assert total(date(2027, 3, 1), v_ibs="0", v_cbs="0", modelo=67).total_documental == (D("100.00"),)


@pytest.mark.parametrize("ruim", [None, True, 1.0, "NaN", "Infinity", "-1", "0.001", "10000000000000"])
def test_valor_incompleto_ou_invalido(ruim):
    with pytest.raises(ValueError):
        total(date(2027, 3, 1), v_ibs=ruim)


@pytest.mark.parametrize("campo,v", [("modelo", 64), ("modelo", "57"), ("ambiente", True), ("ambiente", 3)])
def test_contexto_invalido(campo, v):
    args = dict(modelo=57, ambiente=1, emissao=date(2027, 2, 28), v_tprest="100", v_ibs="0",
                v_cbs="0", v_tot_dfe="100")
    with pytest.raises(ValueError):
        conferir_total(**(args | {campo: v}))


@pytest.mark.parametrize("ambiente,antes,inicio", [
    (1, date(2027, 2, 28), date(2027, 3, 1)),
    (2, date(2027, 2, 7), date(2027, 2, 8)),
])
def test_datas_campos_novos_e_complementos(ambiente, antes, inicio):
    def args(emissao):
        return dict(modelo=57, ambiente=ambiente, emissao=emissao)
    assert conferir_campos_novos(**args(antes)) == ()
    with pytest.raises(ValueError, match="indisponíveis"):
        conferir_campos_novos(**args(antes), prestacao_final="110")
    assert conferir_campos_novos(**args(inicio), prestacao_final="110", receber_final="90",
                                 componentes=[("0", "20")]) == (
        ("vTPrestFinal", D("110")), ("vRecFinal", D("90")),
        ("Comp 1 vCompLiq", D("0")), ("Comp 1 vCompFinal", D("20")))
    conferir_complementos(**args(antes), tipo=1, quantidade=2)
    conferir_complementos(**args(inicio), tipo=1, quantidade=1)
    with pytest.raises(ValueError, match="1119"):
        conferir_complementos(**args(inicio), tipo=1, quantidade=2)


def test_ausencia_nao_confundida_com_zero():
    assert conferir_campos_novos(modelo=67, ambiente=1, emissao=date(2027, 3, 1),
                                receber_liquido="0") == (("vRecLiq", D("0")),)
