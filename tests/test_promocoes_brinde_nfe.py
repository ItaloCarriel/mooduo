"""Prévia local sem assinatura, validação XSD com certificado efêmero."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mooduo.addons.mooduo_entrada import promocoes_brinde_fiscal as F
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz, xsd
from tests.test_fiscal_nfe import assinador as assinador  # fixture efêmera

EMISSAO = datetime(2026, 12, 23, 18, tzinfo=ZoneInfo("America/Porto_Velho"))
NS = {"n": B.NS}


def _caso(crt=3):
    end = B.Endereco("RUA TESTE", "100", "CENTRO", "1100205", "PORTO VELHO", "RO", "76800000")
    emit = B.Emitente("12345678000195", "EMPRESA TESTE LTDA", end, ie="00000000000000", crt=crt)
    dest = B.Destinatario("52998224725", "CLIENTE SINTETICO", end, ind_ie=9)
    prova_dest = {"parceiro": "dest-sintetico", "uf": "RO", "municipio": "1100205",
                  "ind_ie": 9, "ind_final": True, "identidade": "hash-fixture"}
    dados = {"natureza": "REMESSA TESTE", "cfop": "5910", "valor_unitario": "8.205",
             "fundamento": "Cenario sintetico, sem valor fiscal",
             "icms": {"cst": "20", "orig": "0", "mod_bc": "3", "base_unitaria": "6.675",
                      "aliquota": "17.5", "reducao_base": "10"} if crt == 3 else {"cst": "102", "orig": "0"},
             "pis": {"cst": "01", "base_unitaria": "7.005", "aliquota": "1.65"},
             "cofins": {"cst": "01", "base_unitaria": "7.005", "aliquota": "7.6"}, "ipi": None,
             "ibscbs": {"cst": "000", "c_class_trib": "000001", "base_unitaria": "7.005",
                        "ibs_uf": "0.1", "ibs_mun": "0", "cbs": "0.9"} if crt == 3 else None}
    dados = F.normalizar(dados, crt=crt, uf_origem="RO", uf_destino="RO", ind_ie=9, ind_final=True)
    m = {"empresa": "empresa-teste", "produto": "brinde-teste", "ponto": "ponto-teste", "crt": crt,
         "uf_origem": "RO", "uf_destino": "RO", "municipio_origem": "1100205", "municipio_destino": "1100205",
         "ind_ie": 9, "ind_final": True, "inicio": "2026-12-20", "fim": "2026-12-31", "dados": dados}
    linha = {"produto": "brinde-teste", "ponto": "ponto-teste", "quantidade": "3",
             "fiscal": {"versao": 1, "destino": prova_dest, "aprovacao": {"aprovacao": "fixture",
                 "minuta": m, "referencia_rtc": F._referencia_rtc(dados, EMISSAO.date()),
                 "produto_fiscal": {"id": "brinde-teste", "sku": "BR1", "nome": "BRINDE TESTE", "ncm": "39269090",
                                    "unidade": "UN", "cest": "", "gtin": "", "origem": "0"}}}}
    return [linha], dict(empresa="empresa-teste", emitente=emit, destinatario=dest, destino=prova_dest,
                         emissao=EMISSAO)


def _t(xml, caminho):
    return xml.findtext(caminho, namespaces=NS)


@pytest.mark.parametrize("crt", [1, 3])
def test_remessa_homologacao_valor_fiscal_sem_pagamento_e_xsd(crt, assinador):
    linhas, kw = _caso(crt)
    orig = deepcopy(linhas)
    xml, chave = N._montar(linhas, **kw)
    assert linhas == orig
    assert len(chave) == 44
    assert not xsd.tem_assinatura(xml)
    assert _t(xml, ".//n:tpAmb") == "2"
    assert _t(xml, ".//n:mod") == "55"
    assert _t(xml, ".//n:natOp") == "REMESSA TESTE"
    assert _t(xml, ".//n:CFOP") == "5910"
    assert _t(xml, ".//n:qCom") == "3"
    assert _t(xml, ".//n:vProd") == "24.62"
    assert _t(xml, ".//n:ICMSTot/n:vNF") == "24.62"
    assert _t(xml, ".//n:tPag") == "90"
    assert _t(xml, ".//n:vPag") == "0.00"
    assert xml.find(".//n:cobr", NS) is None
    assert xml.find(".//n:vDesc", NS).text == "0.00"
    assert _t(xml, ".//n:PISAliq/n:vBC") == "21.02"
    assert _t(xml, ".//n:PISAliq/n:vPIS") == "0.35"
    assert _t(xml, ".//n:COFINSAliq/n:vCOFINS") == "1.60"
    if crt == 3:
        assert _t(xml, ".//n:ICMS20/n:vBC") == "20.03"
        assert _t(xml, ".//n:ICMS20/n:vICMS") == "3.51"
        assert _t(xml, ".//n:gIBSCBS/n:vBC") == "21.02"
        assert _t(xml, ".//n:gIBSUF/n:vIBSUF") == "0.02"
        assert _t(xml, ".//n:gCBS/n:vCBS") == "0.19"
    else:
        assert _t(xml, ".//n:CSOSN") == "102"
        assert xml.find(".//n:IBSCBS", NS) is None
    # Assina APENAS uma cópia em memória com certificado de teste. O serviço
    # não conhece certificado, SOAP, numeração real nem grava XML.
    copia = deepcopy(xml)
    pacote = matriz.pacote_vigente("nfe", EMISSAO.date())
    assinatura.assinar(copia, id_referencia="NFe" + chave, assinador=assinador, algoritmo=pacote.algoritmo_assinatura)
    assert xsd.tem_assinatura(copia)
    assert xsd.validar(copia, "nfe", "nfe", em=EMISSAO.date()).documento == "nfe"


@pytest.mark.parametrize("mutacao,erro", [
    ("produto", "Cenário fiscal"),
    ("ponto", "Cenário fiscal"),
    ("vigencia", "Cenário fiscal"),
    ("ipi", "IPI"),
    ("valor_zero", "positivo"),
    ("naturezas", "Naturezas fiscais"),
    ("rtc", "desatualizada"),
])
def test_previa_rejeita_divergencia_ou_recorte_nao_coberto(mutacao, erro):
    linhas, kw = _caso()
    p = linhas[0]["fiscal"]["aprovacao"]
    if mutacao in ("produto", "ponto"):
        linhas[0][mutacao] = "divergente"
    elif mutacao == "vigencia":
        p["minuta"]["fim"] = "2026-12-23"
    elif mutacao == "ipi":
        p["minuta"]["dados"]["ipi"] = {"cst": "55", "enq": "999"}
    elif mutacao == "valor_zero":
        p["minuta"]["dados"]["valor_unitario"] = "0.000001"
    elif mutacao == "naturezas":
        outra = deepcopy(linhas[0])
        outra["fiscal"]["aprovacao"]["minuta"]["dados"]["natureza"] = "OUTRA REMESSA"
        linhas.append(outra)
    else:
        p["referencia_rtc"] = None
    with pytest.raises(ValueError, match=erro):
        N._montar(linhas, **kw)


def test_previas_separadas_nao_podem_mudar_ambiente_ou_documento():
    linhas, kw = _caso()
    with pytest.raises(TypeError):
        N._montar(linhas, **kw, ambiente=1)
    with pytest.raises(TypeError):
        N._montar(linhas, **kw, numero=42)


def test_total_multiplos_brindes_soma_centavos_por_linha():
    linhas, kw = _caso()
    outra = deepcopy(linhas[0])
    outra["quantidade"] = "1"
    xml, _ = N._montar(linhas + [outra], **kw)
    assert _t(xml, ".//n:ICMSTot/n:vProd") == "32.83"
    assert _t(xml, ".//n:ICMSTot/n:vPIS") == "0.47"
    assert _t(xml, ".//n:gIBS/n:vIBS") == "0.03"
    assert _t(xml, ".//n:vPag") == "0.00"
    outra["quantidade"] = "100000000000"
    with pytest.raises(ValueError, match="Quantidade"):
        N._montar([outra], **kw)
