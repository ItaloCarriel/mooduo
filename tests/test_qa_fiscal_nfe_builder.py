"""QA — builder da NF-e/NFC-e (emissor/nfe/builder.py): funções numéricas, grupos de impostos, totais e entradas inválidas.

Testes puros (sem banco e sem rede): comparam os campos-chave do XML gerado, não a string inteira. Casos listados em
docs/qa/fiscal_br.md.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd

from tests.qa_fiscal_helpers import assinador_qa, par_qa  # noqa: F401  (fixtures)

NS = {"n": B.NS}
FUSO = dt.timezone(dt.timedelta(hours=-4))


def _end(uf="RO"):
    return B.Endereco("RUA TESTE", "100", "CENTRO", "1100205", "PORTO VELHO", uf, "76800-000", fone="(69) 9999-9999")


def _item(**kw):
    base = dict(codigo="P1", descricao="PRODUTO", ncm="84713012", cfop="5102", unidade="UN", quantidade=D("2"),
                valor_unitario=D("50"),
                icms={"cst": "00", "base": D("100"), "aliquota": D("17.5"), "valor": D("17.50")},
                pis={"cst": "01", "base": D("100"), "aliquota": D("1.65"), "valor": D("1.65")},
                cofins={"cst": "01", "base": D("100"), "aliquota": D("7.6"), "valor": D("7.60")})
    base.update(kw)
    return B.Item(**base)


def _nota(**kw):
    emit = B.Emitente("12345678000195", "EMPRESA TESTE LTDA", _end(), ie="00000000000000", crt=3)
    args = dict(emitente=emit, itens=[_item()], pagamentos=[B.Pagamento("01", D("100"))], numero=7,
                emissao=dt.datetime(2026, 11, 19, 10, 0, tzinfo=FUSO), codigo_numerico=12345678)
    args.update(kw)
    return B.NotaFiscal(**args)


def _txt(raiz, caminho):
    r = raiz.xpath(caminho, namespaces=NS)
    return r[0].text if r else None


# --------------------------------------------------------------------------- formatação numérica
@pytest.mark.parametrize("entrada, esperado", [
    (D("10"), "10.00"), (D("0.005"), "0.01"), (D("0.004"), "0.00"), ("2.345", "2.35"), (None, "0.00"), ("", "0.00"),
    (D("-1.555"), "-1.56"), (D("99999999999.99"), "99999999999.99"),
])
def test_dinheiro_deve_arredondar_meio_para_cima_com_duas_casas(entrada, esperado):
    # Arrange/Act/Assert
    assert B.dinheiro(entrada) == esperado


@pytest.mark.parametrize("entrada, casas, esperado", [
    (D("2"), 4, "2"), (D("2.5000"), 4, "2.5"), (D("0.12345"), 4, "0.1235"), (D("0"), 4, "0"), (D("10.0000000001"), 10,
                                                                                               "10.0000000001"),
])
def test_quant_deve_tirar_zeros_a_direita(entrada, casas, esperado):
    assert B.quant(entrada, casas) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    (D("17.5"), "17.50"), (D("1.65"), "1.65"), (D("0.1"), "0.10"), (D("12"), "12.00"), (D("0.12345"), "0.1235"),
    (D("0"), "0.00"),
])
def test_percentual_deve_ter_de_duas_a_quatro_casas(entrada, esperado):
    assert B.percentual(entrada) == esperado


def test_d_deve_aceitar_decimal_texto_e_vazio():
    assert B.d(D("1.5")) == D("1.5") and B.d("2") == D(2) and B.d(None) == D(0) and B.d("") == D(0)


# --------------------------------------------------------------------------- chave e DV
def test_digito_verificador_deve_dar_zero_quando_o_resto_do_modulo_11_e_0_ou_1():
    # Arrange: chave só de zeros -> soma 0 -> resto 0 -> DV 0
    assert B.digito_verificador("0" * 43) == 0
    # soma 1 (resto 1) também vira 0: o dígito de peso 2 vale 1/2 -> usa dois dígitos para somar 12 (resto 1)
    # peso do último = 2, do penúltimo = 3: 2*3 + 3*2 = 12 -> 12 % 11 = 1
    assert B.digito_verificador("0" * 41 + "23") == 0
    # resto 2 -> DV 9
    assert B.digito_verificador("0" * 42 + "1") == 9


def test_digito_verificador_de_exemplo_conhecido():
    # chave real de teste do repositório (tests/test_fiscal_mdfe.py): DV 3
    assert B.digito_verificador("1126111234567800019555001000000001112345678") == 3


def test_digito_verificador_aceita_cnpj_alfanumerico():
    # NT 2026.004: letra vale ord(c) - 48 (A = 17)
    assert 0 <= B.digito_verificador("11" + "26" + "11" + "12ABC45678000195" + "55" + "001" + "000000001" + "1" + "12345678") <= 9


def test_chave_de_acesso_deve_ter_44_posicoes_e_campos_nos_lugares():
    chave = B.chave_acesso("RO", dt.datetime(2026, 11, 19, 10, tzinfo=FUSO), "12345678000195", 55, 1, 7, 1, 12345678)
    assert len(chave) == 44
    assert chave[:2] == "11" and chave[2:6] == "2611" and chave[6:20] == "12345678000195" and chave[20:22] == "55"
    assert chave[22:25] == "001" and chave[25:34] == "000000007" and chave[34] == "1" and chave[35:43] == "12345678"
    assert int(chave[-1]) == B.digito_verificador(chave[:43])


def test_chave_de_acesso_deve_completar_cnpj_curto_com_zeros():
    chave = B.chave_acesso("AC", dt.datetime(2026, 1, 2, tzinfo=FUSO), "123", 65, 2, 1, 1, 1)
    assert chave[6:20] == "00000000000123" and chave[:2] == "12" and chave[20:22] == "65"


def test_chave_de_acesso_uf_desconhecida_deve_levantar_keyerror():
    with pytest.raises(KeyError):
        B.chave_acesso("XX", dt.datetime(2026, 1, 1, tzinfo=FUSO), "1", 55, 1, 1, 1, 1)


# --------------------------------------------------------------------------- IBS/CBS
def test_calcular_ibscbs_aliquota_cheia_deve_somar_ibs_uf_e_municipio():
    # Arrange/Act
    g = B.calcular_ibscbs(D("1000"), D("0.1"), D("0.05"), D("0.9"), cst="000", c_class_trib="000001")
    # Assert
    assert g["ibs_uf"]["v"] == D("1.00") and g["ibs_mun"]["v"] == D("0.50") and g["cbs"]["v"] == D("9.00")
    assert g["v_ibs"] == D("1.50") and "red" not in g["ibs_uf"]


def test_calcular_ibscbs_com_reducao_geral_deve_aplicar_aos_tres_entes():
    g = B.calcular_ibscbs(D("1000"), D("0.1"), D("0"), D("0.9"), cst="200", c_class_trib="200003", red_aliq=D("60"))
    assert g["cbs"]["v"] == D("3.60") and g["ibs_uf"]["v"] == D("0.40")
    assert g["cbs"]["red"] == {"p_red": D("60"), "p_efet": D("0.3600")}


def test_calcular_ibscbs_reducao_especifica_deve_valer_so_para_o_ente():
    g = B.calcular_ibscbs(D("1000"), D("0.1"), D("0.1"), D("0.9"), cst="200", c_class_trib="200003", red_cbs=D("100"),
                          red_uf=D("50"))
    assert g["cbs"]["v"] == D("0.00") and g["ibs_uf"]["v"] == D("0.50") and g["ibs_mun"]["v"] == D("1.00")


def test_calcular_ibscbs_base_zero_deve_gerar_valores_zero():
    g = B.calcular_ibscbs(D("0"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")
    assert g["v_ibs"] == D("0.00") and g["cbs"]["v"] == D("0.00")


# --------------------------------------------------------------------------- ICMS
def _icms_xml(g):
    pai = etree.Element(f"{{{B.NS}}}imposto")
    B._icms(pai, g)
    return pai


def test_icms_00_deve_levar_base_aliquota_e_valor():
    x = _icms_xml({"cst": "00", "base": D("100"), "aliquota": D("17.5"), "valor": D("17.5"), "orig": "1"})
    assert _txt(x, "n:ICMS/n:ICMS00/n:vBC") == "100.00" and _txt(x, "n:ICMS/n:ICMS00/n:pICMS") == "17.50"
    assert _txt(x, "n:ICMS/n:ICMS00/n:orig") == "1" and _txt(x, "n:ICMS/n:ICMS00/n:modBC") == "3"


@pytest.mark.parametrize("cst", ["40", "41", "50"])
def test_icms_isento_nao_tributado_e_suspenso_usam_o_grupo_40(cst):
    x = _icms_xml({"cst": cst})
    assert _txt(x, "n:ICMS/n:ICMS40/n:CST") == cst


def test_icms_60_sem_st_retido_deve_gerar_so_orig_e_cst():
    x = _icms_xml({"cst": "60"})
    assert _txt(x, "n:ICMS/n:ICMS60/n:CST") == "60" and _txt(x, "n:ICMS/n:ICMS60/n:vBCSTRet") is None


def test_icms_60_com_st_retido_deve_levar_os_valores_retidos():
    x = _icms_xml({"cst": "60", "base_st_retido": D("100"), "aliquota_st": D("18"), "valor_st_retido": D("18")})
    assert _txt(x, "n:ICMS/n:ICMS60/n:vBCSTRet") == "100.00" and _txt(x, "n:ICMS/n:ICMS60/n:pST") == "18.00"
    assert _txt(x, "n:ICMS/n:ICMS60/n:vICMSSTRet") == "18.00" and _txt(x, "n:ICMS/n:ICMS60/n:vICMSSubstituto") == "0.00"


@pytest.mark.parametrize("campo, valor, grupo, tag", [("csosn", "102", "ICMSSN102", "CSOSN"), ("cst", "500", "ICMSSN500", "CSOSN")])
def test_icms_simples_nacional(campo, valor, grupo, tag):
    x = _icms_xml({campo: valor})
    assert _txt(x, f"n:ICMS/n:{grupo}/n:{tag}") == valor


def test_icms_cst_nao_suportado_deve_levantar_not_implemented():
    with pytest.raises(NotImplementedError, match="CST/CSOSN 10"):
        _icms_xml({"cst": "10"})


# --------------------------------------------------------------------------- PIS/COFINS
def _pc(nome, g):
    pai = etree.Element(f"{{{B.NS}}}imposto")
    B._pis_cofins(pai, nome, g)
    return pai


@pytest.mark.parametrize("nome", ["PIS", "COFINS"])
def test_pis_cofins_aliquota_deve_levar_base_percentual_e_valor(nome):
    x = _pc(nome, {"cst": "01", "base": D("100"), "aliquota": D("1.65"), "valor": D("1.65")})
    assert _txt(x, f"n:{nome}/n:{nome}Aliq/n:v{nome}") == "1.65" and _txt(x, f"n:{nome}/n:{nome}Aliq/n:vBC") == "100.00"


@pytest.mark.parametrize("cst", ["04", "05", "06", "07", "08", "09"])
def test_pis_nao_tributado_so_leva_cst(cst):
    x = _pc("PIS", {"cst": cst})
    assert _txt(x, "n:PIS/n:PISNT/n:CST") == cst


@pytest.mark.parametrize("cst", ["49", "50", "99"])
def test_cofins_outras_operacoes_deve_zerar_o_que_nao_veio(cst):
    x = _pc("COFINS", {"cst": cst})
    assert _txt(x, "n:COFINS/n:COFINSOutr/n:vBC") == "0.00" and _txt(x, "n:COFINS/n:COFINSOutr/n:vCOFINS") == "0.00"


def test_pis_cst_nao_suportado_deve_levantar_not_implemented():
    with pytest.raises(NotImplementedError, match="PIS CST 03"):
        _pc("PIS", {"cst": "03"})


def test_cst_de_pis_com_um_digito_e_completado():
    x = _pc("PIS", {"cst": "1", "base": D("1"), "aliquota": D("1"), "valor": D("0.01")})
    assert _txt(x, "n:PIS/n:PISAliq/n:CST") == "01"


# --------------------------------------------------------------------------- IBSCBS (grupos fora do escopo)
@pytest.mark.parametrize("grupo", ["monofasia", "compra_governamental", "credito_presumido", "transferencia_credito",
                                   "estorno_credito", "ajuste_competencia"])
def test_ibscbs_grupo_nao_suportado_deve_falhar_com_o_nome_do_grupo(grupo):
    g = B.calcular_ibscbs(D("100"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")
    g[grupo] = {"x": 1}
    with pytest.raises(NotImplementedError, match=grupo):
        B._ibscbs(etree.Element(f"{{{B.NS}}}imposto"), g)


def test_ibscbs_com_diferimento_deve_gerar_gdif():
    g = B.calcular_ibscbs(D("100"), D("0.1"), D("0"), D("0.9"), cst="510", c_class_trib="510001")
    g["ibs_uf"]["dif"] = {"p": D("50"), "v": D("0.05")}
    pai = etree.Element(f"{{{B.NS}}}imposto")
    B._ibscbs(pai, g)
    assert _txt(pai, "n:IBSCBS/n:gIBSCBS/n:gIBSUF/n:gDif/n:pDif") == "50.00"
    assert _txt(pai, "n:IBSCBS/n:gIBSCBS/n:gIBSUF/n:gDif/n:vDif") == "0.05"


# --------------------------------------------------------------------------- montar(): cabeçalho, totais e destinatário
def test_montar_deve_gerar_cabecalho_e_chave_coerentes():
    # Arrange/Act
    raiz, chave = B.montar(_nota())
    # Assert
    assert raiz.find("n:infNFe", NS).get("Id") == f"NFe{chave}"
    assert _txt(raiz, "n:infNFe/n:ide/n:mod") == "55" and _txt(raiz, "n:infNFe/n:ide/n:nNF") == "7"
    assert _txt(raiz, "n:infNFe/n:ide/n:cNF") == "12345678" and _txt(raiz, "n:infNFe/n:ide/n:cDV") == chave[-1]
    assert _txt(raiz, "n:infNFe/n:ide/n:tpImp") == "1" and _txt(raiz, "n:infNFe/n:ide/n:tpAmb") == "2"
    assert _txt(raiz, "n:infNFe/n:ide/n:dhEmi").endswith("-04:00")


def test_montar_nfce_deve_usar_modelo_65_e_danfe_de_cupom():
    raiz, chave = B.montar(_nota(modelo=65))
    assert _txt(raiz, "n:infNFe/n:ide/n:mod") == "65" and _txt(raiz, "n:infNFe/n:ide/n:tpImp") == "4" and chave[20:22] == "65"


def test_montar_sem_codigo_numerico_deve_sortear_e_manter_a_chave_consistente():
    raiz, chave = B.montar(_nota(codigo_numerico=None))
    assert chave[35:43] == _txt(raiz, "n:infNFe/n:ide/n:cNF")


def test_montar_emissao_sem_fuso_deve_assumir_o_fuso_local():
    raiz, _ = B.montar(_nota(emissao=dt.datetime(2026, 11, 19, 10, 0)))
    assert "T10:00:00" in _txt(raiz, "n:infNFe/n:ide/n:dhEmi")


def test_montar_totais_com_frete_seguro_outras_e_desconto():
    # Arrange: item 2 x 50 = 100; frete 10; seguro 5; outras 3; desconto 8  -> vNF = 100+10+5+3-8 = 110
    it = _item(frete=D("10"), seguro=D("5"), outras=D("3"), desconto=D("8"))
    # Act
    raiz, _ = B.montar(_nota(itens=[it], pagamentos=[B.Pagamento("01", D("110"))]))
    # Assert
    ic = "n:infNFe/n:total/n:ICMSTot/"
    assert _txt(raiz, ic + "n:vProd") == "100.00" and _txt(raiz, ic + "n:vFrete") == "10.00"
    assert _txt(raiz, ic + "n:vSeg") == "5.00" and _txt(raiz, ic + "n:vOutro") == "3.00" and _txt(raiz, ic + "n:vDesc") == "8.00"
    assert _txt(raiz, ic + "n:vNF") == "110.00" and _txt(raiz, "n:infNFe/n:total/n:vProdLiqTot") == "92.00"
    assert _txt(raiz, "n:infNFe/n:det/n:prod/n:vProdLiq") == "92.00"


def test_montar_totais_somam_varios_itens_e_impostos():
    itens = [_item(), _item(codigo="P2", quantidade=D("1"), valor_unitario=D("10.50"),
                            icms={"cst": "00", "base": D("10.50"), "aliquota": D("17.5"), "valor": D("1.84")},
                            pis={"cst": "01", "base": D("10.50"), "aliquota": D("1.65"), "valor": D("0.17")},
                            cofins={"cst": "01", "base": D("10.50"), "aliquota": D("7.6"), "valor": D("0.80")})]
    raiz, _ = B.montar(_nota(itens=itens, pagamentos=[B.Pagamento("01", D("110.50"))]))
    ic = "n:infNFe/n:total/n:ICMSTot/"
    assert _txt(raiz, ic + "n:vProd") == "110.50" and _txt(raiz, ic + "n:vBC") == "110.50"
    assert _txt(raiz, ic + "n:vICMS") == "19.34" and _txt(raiz, ic + "n:vPIS") == "1.82" and _txt(raiz, ic + "n:vCOFINS") == "8.40"
    assert [x.get("nItem") for x in raiz.findall(".//n:det", NS)] == ["1", "2"]


def test_montar_icms_isento_nao_entra_na_base_do_total():
    it = _item(icms={"cst": "40"})
    raiz, _ = B.montar(_nota(itens=[it]))
    assert _txt(raiz, "n:infNFe/n:total/n:ICMSTot/n:vBC") == "0.00" and _txt(raiz, "n:infNFe/n:total/n:ICMSTot/n:vICMS") == "0.00"


def test_montar_pis_nt_nao_soma_valor_no_total():
    it = _item(pis={"cst": "04"}, cofins={"cst": "04"})
    raiz, _ = B.montar(_nota(itens=[it]))
    assert _txt(raiz, "n:infNFe/n:total/n:ICMSTot/n:vPIS") == "0.00"


def test_montar_item_valor_zero_deve_gerar_totais_zero_sem_divisao_por_zero():
    it = _item(valor_unitario=D("0"), icms={"cst": "40"}, pis={"cst": "04"}, cofins={"cst": "04"})
    raiz, _ = B.montar(_nota(itens=[it], pagamentos=[B.Pagamento("90", D("0"))]))
    assert _txt(raiz, "n:infNFe/n:total/n:ICMSTot/n:vNF") == "0.00"
    assert _txt(raiz, "n:infNFe/n:det/n:prod/n:vUnComLiq") == "0"


def test_montar_homologacao_troca_nome_do_destinatario_e_do_primeiro_produto():
    dest = B.Destinatario("98765432000198", "CLIENTE REAL LTDA", _end(), ind_ie=1, ie="123")
    raiz, _ = B.montar(_nota(destinatario=dest, itens=[_item(), _item(descricao="SEGUNDO")]))
    assert "HOMOLOGACAO" in _txt(raiz, "n:infNFe/n:dest/n:xNome")
    assert "HOMOLOGACAO" in _txt(raiz, "n:infNFe/n:det[1]/n:prod/n:xProd")
    assert _txt(raiz, "n:infNFe/n:det[2]/n:prod/n:xProd") == "SEGUNDO"


def test_montar_producao_mantem_o_nome_real():
    dest = B.Destinatario("98765432000198", "CLIENTE REAL LTDA", _end(), ind_ie=1, ie="123")
    raiz, _ = B.montar(_nota(destinatario=dest, ambiente=1))
    assert _txt(raiz, "n:infNFe/n:dest/n:xNome") == "CLIENTE REAL LTDA"
    assert _txt(raiz, "n:infNFe/n:det/n:prod/n:xProd") == "PRODUTO"


def test_montar_destinatario_cpf_deve_usar_tag_cpf_e_so_levar_ie_de_contribuinte():
    dest = B.Destinatario("12345678909", "PESSOA", None, ind_ie=9, ie="999", email="a@b.com")
    raiz, _ = B.montar(_nota(destinatario=dest))
    assert _txt(raiz, "n:infNFe/n:dest/n:CPF") == "12345678909" and _txt(raiz, "n:infNFe/n:dest/n:CNPJ") is None
    assert _txt(raiz, "n:infNFe/n:dest/n:IE") is None and _txt(raiz, "n:infNFe/n:dest/n:email") == "a@b.com"
    assert raiz.find(".//n:enderDest", NS) is None


def test_montar_sem_destinatario_nao_gera_grupo_dest():
    raiz, _ = B.montar(_nota(destinatario=None))
    assert raiz.find(".//n:dest", NS) is None


def test_montar_endereco_do_emitente_limpa_cep_e_fone_e_complementa_pais():
    raiz, _ = B.montar(_nota())
    e = "n:infNFe/n:emit/n:enderEmit/"
    assert _txt(raiz, e + "n:CEP") == "76800000" and _txt(raiz, e + "n:fone") == "6999999999"
    assert _txt(raiz, e + "n:cPais") == "1058" and _txt(raiz, e + "n:xPais") == "Brasil"


def test_montar_emitente_com_im_cnae_fantasia_e_regime_ibscbs():
    emit = B.Emitente("12345678000195", "EMPRESA", _end(), ie="123", crt=1, fantasia="FANTASIA", im="55", cnae="4751201",
                      tp_regime_ibscbs="1")
    raiz, _ = B.montar(_nota(emitente=emit))
    e = "n:infNFe/n:emit/"
    assert _txt(raiz, e + "n:xFant") == "FANTASIA" and _txt(raiz, e + "n:IM") == "55" and _txt(raiz, e + "n:CNAE") == "4751201"
    assert _txt(raiz, e + "n:CRT") == "1" and _txt(raiz, e + "n:tpRegimeIBSCBS") == "1"


def test_montar_pagamento_99_exige_descricao_padrao_e_ind_pag_a_prazo():
    nf = _nota(pagamentos=[B.Pagamento("99", D("100"))], ind_pag_a_vista=False)
    raiz, _ = B.montar(nf)
    assert _txt(raiz, "n:infNFe/n:pag/n:detPag/n:xPag") == "OUTROS" and _txt(raiz, "n:infNFe/n:pag/n:detPag/n:indPag") == "1"


def test_montar_varios_pagamentos_geram_varios_detpag():
    raiz, _ = B.montar(_nota(pagamentos=[B.Pagamento("01", D("40")), B.Pagamento("17", D("60"))]))
    assert [x.text for x in raiz.findall(".//n:detPag/n:tPag", NS)] == ["01", "17"]


def test_montar_informacoes_complementares_e_responsavel_tecnico():
    rt = {"cnpj": "11222333000181", "contato": "Fulano", "email": "f@x.com", "fone": "69999999999"}
    raiz, _ = B.montar(_nota(informacao_complementar="Obs importante", responsavel_tecnico=rt,
                             itens=[_item(informacao_adicional="info do item")]))
    assert _txt(raiz, "n:infNFe/n:infAdic/n:infCpl") == "Obs importante"
    assert _txt(raiz, "n:infNFe/n:infRespTec/n:CNPJ") == "11222333000181"
    assert _txt(raiz, "n:infNFe/n:det/n:infAdProd") == "info do item"


def test_montar_cest_e_cmunfgibs_opcionais_so_aparecem_quando_informados():
    raiz, _ = B.montar(_nota(cod_municipio_ibs="1100205", itens=[_item(cest="0302100")]))
    assert _txt(raiz, "n:infNFe/n:ide/n:cMunFGIBS") == "1100205" and _txt(raiz, "n:infNFe/n:det/n:prod/n:CEST") == "0302100"
    raiz2, _ = B.montar(_nota())
    assert _txt(raiz2, "n:infNFe/n:ide/n:cMunFGIBS") is None and _txt(raiz2, "n:infNFe/n:det/n:prod/n:CEST") is None


def test_montar_totais_ibscbs_somam_os_itens():
    ib = B.calcular_ibscbs(D("100"), D("0.1"), D("0.05"), D("0.9"), cst="000", c_class_trib="000001")
    raiz, _ = B.montar(_nota(itens=[_item(ibscbs=ib), _item(codigo="P2", ibscbs=ib)]))
    t = "n:infNFe/n:total/n:IBSCBSTot/"
    assert _txt(raiz, t + "n:vBCIBSCBS") == "200.00" and _txt(raiz, t + "n:gIBS/n:vIBS") == "0.30"
    assert _txt(raiz, t + "n:gCBS/n:vCBS") == "1.80"
    assert len(raiz.findall(".//n:det/n:imposto/n:IBSCBS", NS)) == 2


def test_montar_sem_ibscbs_nao_gera_total_ibscbs():
    raiz, _ = B.montar(_nota())
    assert raiz.find(".//n:IBSCBSTot", NS) is None


# --------------------------------------------------------------------------- contingência
def test_montar_contingencia_sem_data_ou_justificativa_deve_falhar():
    with pytest.raises(ValueError, match="contingência"):
        B.montar(_nota(tp_emis=9))
    with pytest.raises(ValueError, match="contingência"):
        B.montar(_nota(tp_emis=9, contingencia_em=dt.datetime(2026, 11, 19, 9, tzinfo=FUSO)))


def test_montar_contingencia_completa_gera_dhcont_e_xjust():
    raiz, chave = B.montar(_nota(modelo=65, tp_emis=9, contingencia_em=dt.datetime(2026, 11, 19, 9, tzinfo=FUSO),
                                 contingencia_motivo="Sem comunicacao com a SEFAZ por queda de link"))
    assert _txt(raiz, "n:infNFe/n:ide/n:tpEmis") == "9" and chave[34] == "9"
    assert _txt(raiz, "n:infNFe/n:ide/n:dhCont").startswith("2026-11-19T09:00:00")
    assert "queda de link" in _txt(raiz, "n:infNFe/n:ide/n:xJust")


# --------------------------------------------------------------------------- validade no XSD oficial (quando instalado)
def test_nota_qa_completa_assinada_valida_no_xsd_oficial(assinador_qa):
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")
    ib = B.calcular_ibscbs(D("100"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")
    dest = B.Destinatario("98765432000198", "CLIENTE LTDA", _end(), ind_ie=1, ie="00000000000001")
    nf = _nota(destinatario=dest, itens=[_item(ibscbs=ib, frete=D("10"), desconto=D("5"))],
               pagamentos=[B.Pagamento("17", D("105"))], informacao_complementar="QA")
    raiz, _ = B.montar(nf)
    T.assinar_nfe(raiz, assinador_qa, em=dt.date(2026, 11, 19))
    xsd.validar(raiz, "nfe", "nfe", em=dt.date(2026, 11, 19))
