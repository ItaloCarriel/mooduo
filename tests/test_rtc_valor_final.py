from datetime import date
from decimal import Decimal

import pytest

from mooduo.rtc_valor_final import fase_nt, somar_valores_finais, validar_valores_finais


@pytest.mark.parametrize(("ambiente", "dia", "fase"), [
    (2, date(2027, 1, 24), "anterior"), (2, date(2027, 1, 25), "opcional"),
    (2, date(2027, 3, 14), "opcional"), (2, date(2027, 3, 15), "obrigatorio"),
    (1, date(2027, 3, 14), "anterior"), (1, date(2027, 3, 15), "opcional"),
    (1, date(2027, 4, 4), "opcional"), (1, date(2027, 4, 5), "obrigatorio"),
])
def test_cronograma(ambiente, dia, fase):
    assert fase_nt(dia, ambiente) == fase


def valida(itens, totais=None, *, dia=date(2027, 4, 5), ambiente=1, finalidade=1, modelo=55):
    return validar_valores_finais(modelo=modelo, finalidade=finalidade, data_autorizacao=dia,
                                  ambiente=ambiente, itens=itens, totais=totais if totais is not None else {})


def item(**kwargs):
    return {"vProd": "100.00", "qCom": "2", "vUnComFinal": "55.00", "vProdFinal": "110.00", **kwargs}


def codigos(erros):
    return {e.codigo_nt for e in erros}


def test_antes_da_implantacao_nao_exige_e_nao_adiciona_campos():
    antigo = {"vProd": "100", "qCom": "2", "vIBS": "0.10", "vCBS": "10.40"}
    assert not valida([antigo], dia=date(2027, 2, 28))
    assert valida([item()], dia=date(2027, 3, 14))[0].codigo_nt is None
    assert not valida([antigo], dia=date(2027, 3, 15))
    assert codigos(valida([antigo])) == {1369}


@pytest.mark.parametrize("modelo", [55, 65])
def test_valores_explicitos_e_totais_preservam_original(modelo):
    i = item(vDesc="10", vDescLiq="8", vDescFinal="11", vFrete="5", vFreteLiq="4", vFreteFinal="6",
             vSeg="0", vSegLiq="0", vSegFinal="0", vOutro="3", vOutroLiq="3", vOutroFinal="3.30")
    copia = dict(i)
    total = somar_valores_finais([i, item(vUnComFinal="50.00", vProdFinal="100.00")])
    assert total["vProdFinalTot"] == Decimal("210.00")
    assert total["vSegFinalTot"] == 0  # zeros explícitos também exigem total
    assert total["vDescFinalTot"] == 11 and total["vOutroLiqTot"] == 3
    assert not valida([i, item(vUnComFinal="50.00", vProdFinal="100.00")], total, modelo=modelo)
    assert i == copia


def test_tolerancia_arredondamento_e_devolucao():
    i = item(vUnComFinal="55.0025", vProdFinal="110.02")
    assert not valida([i], somar_valores_finais([i]))  # esperado 110.01; diferença 0.01
    i["vProdFinal"] = "110.03"
    assert codigos(valida([i], somar_valores_finais([i]))) == {1370}
    assert not valida([i], somar_valores_finais([i]), finalidade=4)
    i["vProdFinal"] = "99.99"
    assert 1371 in codigos(valida([i], somar_valores_finais([i]), finalidade=4))


@pytest.mark.parametrize(("campo", "obrig", "ausente", "menor", "maior"), [
    ("vFrete", 1372, 1376, 1377, 1378), ("vSeg", 1373, 1379, 1380, 1381),
    ("vDesc", 1374, 1382, 1383, 1384), ("vOutro", 1375, 1385, 1386, 1387),
])
def test_regras_componentes(campo, obrig, ausente, menor, maior):
    i = item(**{campo: "5"})
    assert codigos(valida([i], somar_valores_finais([i]))) == {obrig}
    assert not valida([i], somar_valores_finais([i]), dia=date(2027, 4, 4))
    i = item(**{campo + "Liq": "6", campo + "Final": "4"})
    assert ausente in codigos(valida([i], somar_valores_finais([i])))
    i[campo] = "5"
    assert codigos(valida([i], somar_valores_finais([i]))) == {menor, maior}


@pytest.mark.parametrize(("campo", "codigo"), [
    ("vProdFinal", 1388), ("vDescLiq", 1390), ("vDescFinal", 1392),
    ("vFreteLiq", 1394), ("vFreteFinal", 1396), ("vSegLiq", 1398),
    ("vSegFinal", 1400), ("vOutroLiq", 1402), ("vOutroFinal", 1404),
])
def test_regras_total(campo, codigo):
    i = item(vDesc="1", vDescLiq="1", vDescFinal="1", vFrete="1", vFreteLiq="1", vFreteFinal="1",
             vSeg="1", vSegLiq="1", vSegFinal="1", vOutro="1", vOutroLiq="1", vOutroFinal="1")
    t = somar_valores_finais([i])
    nome = campo + "Tot"
    total = dict(t)
    del total[nome]
    assert codigos(valida([i], total)) == {codigo}
    total[nome] = t[nome] + Decimal("0.01")
    assert codigos(valida([i], total)) == {codigo + 1}


@pytest.mark.parametrize("v", [float("inf"), 1.1, True, "NaN", "-1", "1.001", "10000000000000"])
def test_dominio_monetario_exato(v):
    i = item(vProdFinal=v)
    with pytest.raises((ValueError, TypeError), match="vProdFinal"):
        valida([i])


def test_grupos_incompletos():
    i = item(vUnComFinal=None, vDesc="0", vDescLiq="0")
    erros = valida([i], somar_valores_finais([i]), dia=date(2027, 3, 15))
    assert {(e.campo, e.codigo_nt) for e in erros} == {("vProdFinal", None), ("vDescFinal", None)}


def test_so_documentos_nf_e_nfce():
    with pytest.raises(ValueError, match="NF-e e NFC-e"):
        valida([item()], modelo=57)
