"""Testes das referências legais, sem cálculo ou transmissão de tributos."""
from datetime import date, datetime
from decimal import Decimal as D, localcontext

import pytest

from mooduo.rtc_aliquotas_2027 import arredondar_pp, referencia_art5, referencia_ordinaria


def ordinaria(data=date(2027, 3, 1), **kw):
    params = dict(transicao_vigente=True, enquadramento_confirmado=True,
                  ausencia_lei_especifica_confirmada=True, compra_publica_elegivel=False)
    return referencia_ordinaria(data, **(params | kw))


@pytest.mark.parametrize("dia,etapa", [
    (date(2027, 1, 1), "transicao_documental_sem_cobranca"),
    (date(2027, 2, 28), "transicao_documental_sem_cobranca"),
    (date(2027, 3, 1), "apos_transicao_revisar_exigibilidade"),
    (date(2027, 12, 31), "apos_transicao_revisar_exigibilidade"),
])
def test_ordinaria(dia, etapa):
    r = ordinaria(dia)
    assert (r.aliquotas.cbs, r.aliquotas.ibs_uf, r.aliquotas.ibs_mun) == (D("10.400"), D(".050"), D(".050"))
    assert r.aliquotas.ibs_distrital == D(".100")
    assert r.aliquotas.agregado == D("10.500")
    assert r.etapa == etapa and r.aplicar_automaticamente is False


@pytest.mark.parametrize("data", [date(2026, 12, 31), date(2028, 1, 1), datetime(2027, 1, 1), "2027-01-01"])
def test_vigencia_limitada(data):
    with pytest.raises(ValueError, match="2027"):
        ordinaria(data)


def test_sem_presumir_decisao_judicial():
    with pytest.raises(ValueError, match="acordo judicial"):
        ordinaria(date(2027, 2, 28), transicao_vigente=False)


@pytest.mark.parametrize("kw", [
    {"enquadramento_confirmado": False},
    {"enquadramento_confirmado": 1},
    {"compra_publica_elegivel": None},
    {"ausencia_lei_especifica_confirmada": False},
    {"aliquota_lei_especifica": "11.1"},
    {"ausencia_lei_especifica_confirmada": False, "aliquota_lei_especifica": "11.1"},
    {"fonte_lei_especifica": "ato"},
])
def test_nao_inferir_enquadramento_ou_lei(kw):
    with pytest.raises(ValueError):
        ordinaria(**kw)


def test_lei_especifica_apenas_sintetica():
    # A taxa é propositalmente hipotética: não representa um diploma real.
    r = ordinaria(ausencia_lei_especifica_confirmada=False, aliquota_lei_especifica="11.2345",
                  fonte_lei_especifica="HIPOTESE QA")
    assert r.aliquotas.cbs == D("11.135")
    assert "HIPOTESE QA" in r.base_legal and not r.aplicar_automaticamente


def test_redutor_publico_arredonda_cada_componente():
    r = ordinaria(compra_publica_elegivel=True)
    assert (r.aliquotas.cbs, r.aliquotas.ibs_uf, r.aliquotas.ibs_mun) == (D("6.271"), D(".030"), D(".030"))
    assert r.aliquotas.ibs_distrital == D(".060")  # soma dos componentes já arredondados


@pytest.mark.parametrize("inciso,cbs,uf,mun,total", [
    ("I", "10.746", ".052", ".052", "10.85"),
    ("II", "8.766", ".042", ".042", "8.85"),
    ("III", ".990", ".005", ".005", "1"),
    ("IV", "2.060", ".010", ".010", "2.08"),
    ("V", ".524", ".003", ".003", ".53"),
    ("VI", "3.616", ".017", ".017", "3.65"),
    ("VII", "3.616", ".017", ".017", "3.65"),
])
def test_art5_segregado(inciso, cbs, uf, mun, total):
    r = referencia_art5(date(2027, 3, 1), inciso, transicao_vigente=True,
                        enquadramento_confirmado=True, compra_publica_elegivel=False)
    assert (r.aliquotas.cbs, r.aliquotas.ibs_uf, r.aliquotas.ibs_mun) == tuple(map(D, (cbs, uf, mun)))
    assert r.aliquotas.agregado == D(total) and r.aplicar_automaticamente is False


@pytest.mark.parametrize("inciso,confirmado,publico", [("VIII", True, False), ("I", False, False), ("V", True, True)])
def test_art5_nao_inferir_ou_acumular(inciso, confirmado, publico):
    with pytest.raises(ValueError):
        referencia_art5(date(2027, 3, 1), inciso, transicao_vigente=True,
                        enquadramento_confirmado=confirmado, compra_publica_elegivel=publico)


@pytest.mark.parametrize("entrada,esperado", [("0.0005", ".001"), (".03049", ".030"), (".0305", ".031")])
def test_arredondamento(entrada, esperado):
    with localcontext() as ctx:
        ctx.prec = 5
        assert arredondar_pp(entrada) == D(esperado)


@pytest.mark.parametrize("valor", ["NaN", "Infinity", "-1", "101", 0.05, True, None])
def test_percentual_limite(valor):
    with pytest.raises(ValueError):
        arredondar_pp(valor)
