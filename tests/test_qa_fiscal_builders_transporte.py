"""QA — builders do MDF-e, CT-e e DPS da NFS-e Nacional: validação de entrada, campos-chave do XML e limites.

Testes puros (sem banco/rede). Os campos são lidos do XML por XPath; a validade no XSD oficial é conferida só quando
os pacotes estão instalados. Casos listados em docs/qa/fiscal_br.md.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as C
from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as CT
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as M
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import transmitter as MT
from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import calcular_ibscbs
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as N
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from tests.qa_fiscal_helpers import assinador_qa, par_qa  # noqa: F401  (fixtures)

FUSO = dt.timezone(dt.timedelta(hours=-4))
CH1 = "11261112345678000195550010000000011123456783"
CH2 = "11261112345678000195550010000000021123456784"
CH_CTE = "11261112345678000195570010000000011123456780"
HOJE = dt.date(2026, 11, 20)


def _x(raiz, caminho, ns):
    r = raiz.xpath(caminho, namespaces={"n": ns})
    return r[0].text if r else None


# =========================================================================== MDF-e
def _emit():
    end = M.EnderecoEmit("RUA TESTE", "", "CENTRO", "1100205", "PORTO VELHO", "RO", "76.800-000", complemento="SALA 2",
                         fone="(69) 9999-9999", email="x@y.com")
    return M.EmitenteMdfe("12345678000195", "TRANSPORTADORA TESTE LTDA", end, ie="00000000000000", fantasia="TRANSP")


def _mdfe(**kw):
    args = dict(
        emitente=_emit(), numero=5, uf_ini="RO", uf_fim="AC", tp_emit=2, carregamentos=[M.Local("1100205", "PORTO VELHO")],
        descargas=[M.Descarga(M.Local("1200401", "RIO BRANCO"), [M.DocTransportado(CH1), M.DocTransportado(CH2)])],
        tracao=M.Veiculo("abc-1d23", 8000, cap_kg=14000, renavam="123.456.789-01", uf="RO", tp_rod="03", tp_car="02",
                         interno="V-1"),
        condutores=[M.Condutor("JOAO DA SILVA", "123.456.789-09")], valor_carga=D("1500.50"), peso_carga=D("820.5"),
        percurso=["AM"], emissao=dt.datetime(2026, 11, 20, 9, tzinfo=FUSO), codigo_numerico=12345678,
        produto={"tp_carga": "05", "descricao": "CARGA GERAL", "ncm": "8471.30.12", "ean": "7891234567895"})
    args.update(kw)
    return M.MDFe(**args)


NSM = M.NS


def test_mdfe_deve_gerar_ide_emitente_e_totais_coerentes():
    # Arrange/Act
    raiz, chave = M.montar(_mdfe())
    # Assert
    assert raiz.find(f"{{{NSM}}}infMDFe").get("Id") == f"MDFe{chave}" and chave[20:22] == "58"
    p = "n:infMDFe/"
    assert _x(raiz, p + "n:ide/n:nMDF", NSM) == "5" and _x(raiz, p + "n:ide/n:UFIni", NSM) == "RO"
    assert _x(raiz, p + "n:ide/n:tpEmit", NSM) == "2" and _x(raiz, p + "n:ide/n:tpTransp", NSM) is None
    assert _x(raiz, p + "n:ide/n:infPercurso/n:UFPer", NSM) == "AM"
    assert _x(raiz, p + "n:tot/n:qNFe", NSM) == "2" and _x(raiz, p + "n:tot/n:qCTe", NSM) is None
    assert _x(raiz, p + "n:tot/n:vCarga", NSM) == "1500.50" and _x(raiz, p + "n:tot/n:qCarga", NSM) == "820.5000"
    assert _x(raiz, p + "n:emit/n:CNPJ", NSM) == "12345678000195" and _x(raiz, p + "n:emit/n:enderEmit/n:nro", NSM) == "S/N"
    assert _x(raiz, p + "n:emit/n:enderEmit/n:CEP", NSM) == "76800000"


def test_mdfe_veiculo_deve_normalizar_placa_renavam_e_condutor():
    raiz, _ = M.montar(_mdfe())
    t = "n:infMDFe/n:infModal/n:rodo/n:veicTracao/"
    assert _x(raiz, t + "n:placa", NSM) == "ABC1D23" and _x(raiz, t + "n:RENAVAM", NSM) == "12345678901"
    assert _x(raiz, t + "n:condutor/n:CPF", NSM) == "12345678909" and _x(raiz, t + "n:cInt", NSM) == "V-1"
    assert _x(raiz, t + "n:capKG", NSM) == "14000" and _x(raiz, t + "n:UF", NSM) == "RO"


def test_mdfe_produto_predominante_limpa_ncm_e_ean():
    raiz, _ = M.montar(_mdfe())
    assert _x(raiz, "n:infMDFe/n:prodPred/n:NCM", NSM) == "84713012"
    assert _x(raiz, "n:infMDFe/n:prodPred/n:cEAN", NSM) == "7891234567895"


def test_mdfe_cte_e_nfe_sao_separados_por_tipo():
    docs = [M.DocTransportado(CH_CTE, "cte"), M.DocTransportado(CH1, "nfe")]
    raiz, _ = M.montar(_mdfe(descargas=[M.Descarga(M.Local("1200401", "RIO BRANCO"), docs)]))
    assert _x(raiz, "n:infMDFe/n:tot/n:qCTe", NSM) == "1" and _x(raiz, "n:infMDFe/n:tot/n:qNFe", NSM) == "1"
    assert _x(raiz, "n:infMDFe/n:infDoc/n:infMunDescarga/n:infCTe/n:chCTe", NSM) == CH_CTE
    assert _x(raiz, "n:infMDFe/n:infDoc/n:infMunDescarga/n:infNFe/n:chNFe", NSM) == CH1


def test_mdfe_lacres_autorizados_e_informacoes_adicionais():
    m = _mdfe(lacres=["L1", "L2"], autorizados=["11222333000181", "12345678909"], info_fisco="Fisco", info_complementar="Compl",
              inicio_viagem=dt.datetime(2026, 11, 21, 6, tzinfo=FUSO))
    raiz, _ = M.montar(m)
    assert [e.text for e in raiz.xpath("//n:lacRodo/n:nLacre", namespaces={"n": NSM})] == ["L1", "L2"]
    assert [e.tag.split("}")[1] for e in raiz.xpath("//n:autXML/*", namespaces={"n": NSM})] == ["CNPJ", "CPF"]
    assert _x(raiz, "n:infMDFe/n:infAdic/n:infCpl", NSM) == "Compl" and _x(raiz, "n:infMDFe/n:infAdic/n:infAdFisco", NSM) == "Fisco"
    assert _x(raiz, "n:infMDFe/n:ide/n:dhIniViagem", NSM)


def test_mdfe_ate_dez_autorizados_apenas():
    raiz, _ = M.montar(_mdfe(autorizados=[f"{11222333000100 + i}" for i in range(12)]))
    assert len(raiz.xpath("//n:autXML", namespaces={"n": NSM})) == 10


def test_mdfe_texto_longo_e_truncado_a_60_caracteres():
    raiz, _ = M.montar(_mdfe(carregamentos=[M.Local("1100205", "P" * 100)]))
    assert len(_x(raiz, "n:infMDFe/n:ide/n:infMunCarrega/n:xMunCarrega", NSM)) == 60


def test_mdfe_inicio_de_viagem_sem_fuso_assume_o_local():
    raiz, _ = M.montar(_mdfe(inicio_viagem=dt.datetime(2026, 11, 21, 6, 30)))
    assert "T06:30:00" in _x(raiz, "n:infMDFe/n:ide/n:dhIniViagem", NSM)


def _prestador(**kw):
    pag = M.PagamentoFrete("98765432000110", "AUTONOMO", [M.ComponenteFrete("04", D("1000")),
                                                          M.ComponenteFrete("99", D("5"), "Outros")],
                           D("1005"), a_prazo=True, parcelas=[M.Parcela("1", dt.date(2026, 12, 20), D("1005"))], pix="69999999999",
                           adiantamento=D("100"), alto_desempenho=True)
    args = dict(tp_emit=1, tp_transp=1, rntrc="1234567", ciots=[M.Ciot("123456789012", "12345678000195")],
                vales=[M.ValePedagio("11222333000181", D("80"), cpf_pagador="12345678909", n_compra="9876", tipo="01")],
                categoria_veiculo="04",
                contratantes=[M.Contratante("55666777000199", "CONTRATANTE", numero_contrato="C-1", valor_contrato=D("1005"))],
                pagamentos=[pag],
                seguros=[M.Seguro(2, resp_documento="55666777000199", seguradora="SEG", seguradora_cnpj="33444555000166",
                                  apolice="AP1", averbacoes=["A1", "A2"])],
                reboques=[M.Veiculo("XYZ9K88", 6000, cap_kg=25000, tp_car="03", uf="RO")])
    args.update(kw)
    return _mdfe(**args)


def test_mdfe_prestador_deve_gerar_antt_ciot_vale_pagamento_e_seguro():
    raiz, _ = M.montar(_prestador())
    a = "n:infMDFe/n:infModal/n:rodo/n:infANTT/"
    assert _x(raiz, a + "n:RNTRC", NSM) == "01234567" and _x(raiz, a + "n:infCIOT/n:CIOT", NSM) == "123456789012"
    assert _x(raiz, a + "n:valePed/n:disp/n:CPFPg", NSM) == "12345678909"
    assert _x(raiz, a + "n:valePed/n:categCombVeic", NSM) == "04"
    assert _x(raiz, a + "n:infContratante/n:infContrato/n:vContratoGlobal", NSM) == "1005.00"
    p = a + "n:infPag/"
    assert _x(raiz, p + "n:vContrato", NSM) == "1005.00" and _x(raiz, p + "n:indPag", NSM) == "1"
    assert _x(raiz, p + "n:infPrazo/n:nParcela", NSM) == "001" and _x(raiz, p + "n:infBanc/n:PIX", NSM) == "69999999999"
    assert _x(raiz, p + "n:indAltoDesemp", NSM) == "1" and _x(raiz, p + "n:vAdiant", NSM) == "100.00"
    assert _x(raiz, p + "n:Comp[2]/n:xComp", NSM) == "Outros"
    s = "n:infMDFe/n:seg/"
    assert _x(raiz, s + "n:infResp/n:respSeg", NSM) == "2" and _x(raiz, s + "n:infResp/n:CNPJ", NSM) == "55666777000199"
    assert [e.text for e in raiz.xpath("//n:nAver", namespaces={"n": NSM})] == ["A1", "A2"]
    assert _x(raiz, "n:infMDFe/n:infModal/n:rodo/n:veicReboque/n:capKG", NSM) == "25000"


def test_mdfe_pagamento_a_vista_e_formas_de_conta_bancaria_ou_ipef():
    pag = M.PagamentoFrete("98765432000110", "", [M.ComponenteFrete("04", D("10"))], D("10"), cod_banco="001",
                           cod_agencia="1234-5")
    raiz, _ = M.montar(_prestador(pagamentos=[pag]))
    b = "n:infMDFe/n:infModal/n:rodo/n:infANTT/n:infPag/"
    assert _x(raiz, b + "n:indPag", NSM) == "0" and _x(raiz, b + "n:infPrazo", NSM) is None
    assert _x(raiz, b + "n:infBanc/n:codBanco", NSM) == "001" and _x(raiz, b + "n:infBanc/n:codAgencia", NSM) == "12345"
    pag2 = M.PagamentoFrete("98765432000110", "X", [M.ComponenteFrete("04", D("10"))], D("10"), cnpj_ipef="11.222.333/0001-81")
    raiz2, _ = M.montar(_prestador(pagamentos=[pag2]))
    assert _x(raiz2, b + "n:infBanc/n:CNPJIPEF", NSM) == "11222333000181"


def test_mdfe_contratante_estrangeiro_usa_id_estrangeiro():
    c = M.Contratante("AB12345", "GRINGO", estrangeiro=True)
    raiz, _ = M.montar(_prestador(contratantes=[c]))
    assert _x(raiz, "n:infMDFe/n:infModal/n:rodo/n:infANTT/n:infContratante/n:idEstrangeiro", NSM) == "AB12345"


def test_mdfe_proprietario_isento_do_veiculo_de_terceiro():
    prop = M.Proprietario("98765432000110", "87654321", "DONO", "isento", "RO", "1")
    tr = M.Veiculo("ABC1D23", 8000, cap_kg=10, proprietario=prop)
    raiz, _ = M.montar(_mdfe(tracao=tr))
    t = "n:infMDFe/n:infModal/n:rodo/n:veicTracao/n:prop/"
    assert _x(raiz, t + "n:IE", NSM) == "isento" and _x(raiz, t + "n:tpProp", NSM) == "1"
    assert _x(raiz, t + "n:RNTRC", NSM) == "87654321"


@pytest.mark.parametrize("ajuste, trecho", [
    (dict(modal=2), "rodoviário"),
    (dict(tp_emit=9), "tipo de emitente"),
    (dict(tp_emit=1, tp_transp=None), "tipo de transportador"),
    (dict(tp_emit=1, tp_transp=7), "tipo de transportador"),
    (dict(tp_emit=2, tp_transp=1), "carga própria"),
    (dict(uf_ini="XX"), "UF"),
    (dict(uf_fim="ZZ"), "UF"),
    (dict(carregamentos=[]), "carregamento"),
    (dict(carregamentos=[M.Local("1100205", "X")] * 51), "carregamento"),
    (dict(descargas=[]), "descarga"),
    (dict(descargas=[M.Descarga(M.Local("1200401", "RB"), [])]), "documento"),
    (dict(condutores=[]), "condutores"),
    (dict(condutores=[M.Condutor("A", "1")] * 11), "condutores"),
    (dict(reboques=[M.Veiculo("AAA1A11", 1)] * 4), "reboques"),
    (dict(percurso=["AM"] * 26), "percurso"),
    (dict(descargas=[M.Descarga(M.Local("1", "X"), [M.DocTransportado("123")])]), "chave"),
    (dict(descargas=[M.Descarga(M.Local("1", "X"), [M.DocTransportado(CH1), M.DocTransportado(CH1)])]), "repetido"),
    (dict(valor_carga=D("0")), "maiores que zero"),
    (dict(peso_carga=D("-1")), "maiores que zero"),
])
def test_mdfe_entrada_invalida_nao_gera_xml(ajuste, trecho):
    erro = NotImplementedError if "modal" in ajuste else ValueError
    with pytest.raises(erro, match=trecho):
        M.montar(_mdfe(**ajuste))


def test_mdfe_pessoa_sem_documento_deve_falhar():
    pag = M.PagamentoFrete("", "X", [M.ComponenteFrete("04", D("1"))], D("1"), pix="1")
    with pytest.raises(ValueError, match="documento"):
        M.montar(_prestador(pagamentos=[pag]))


def test_mdfe_qrcode_e_inf_supl():
    raiz, chave = M.montar(_mdfe())
    assert M.qrcode(chave, 2, "https://x/qr") == f"https://x/qr?chMDFe={chave}&tpAmb=2"
    supl = M.inf_mdfe_supl(raiz, "https://x/qr", chave, 2)
    assert raiz.find(f"{{{NSM}}}infMDFeSupl") is not None and chave in supl[0].text


def test_mdfe_assinado_e_valido_no_xsd_oficial(assinador_qa):
    xsd._schema.cache_clear()
    if xsd.faltando("mdfe"):
        pytest.skip("XSD oficiais do MDF-e não instalados")
    raiz, chave = M.montar(_prestador())
    M.inf_mdfe_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode", chave, 2)
    MT.assinar_mdfe(raiz, assinador_qa, em=HOJE)
    xsd.validar(raiz, "mdfe", "mdfe", em=HOJE)


# =========================================================================== CT-e
NSC = C.NS


def _cend(cmun="1100205", mun="PORTO VELHO", uf="RO"):
    return C.Endereco("RUA TESTE", "", "CENTRO", cmun, mun, uf, "76800-000", complemento="LJ 1", fone="(69) 9999-9999")


def _cte(**kw):
    emit = C.EmitenteCTe("12345678000195", "TRANSPORTADORA TESTE LTDA", _cend(), "00000000000000", crt=3, fantasia="TRANSP")
    rem = C.Parte("11222333000181", "REMETENTE LTDA", _cend(), ie="123456", fantasia="REM", email="r@x.com", fone="69999999999")
    dest = C.Parte("98765432000110", "DESTINATARIO LTDA", _cend("1200401", "RIO BRANCO", "AC"), ie="ISENTO")
    args = dict(emitente=emit, numero=3, cfop="6353", natureza="PRESTACAO DE SERVICO DE TRANSPORTE", remetente=rem,
                destinatario=dest, valor_prestacao=D("1000"), carga_valor=D("1500.50"), carga_peso=D("820.5"),
                produto="CARGA GERAL", chaves_nfe=[CH1, CH2], mun_ini=("1100205", "PORTO VELHO", "RO"),
                mun_fim=("1200401", "RIO BRANCO", "AC"), rntrc="12345678", tomador=0, ind_ie_toma=1,
                icms={"cst": "00", "base": D("1000"), "aliquota": D("12"), "valor": D("120")},
                componentes=[("Frete valor", D("900")), ("Pedagio nome muito longo demais", D("100"))],
                emissao=dt.datetime(2026, 11, 20, 9, tzinfo=FUSO), codigo_numerico=12345678)
    args.update(kw)
    return C.CTe(**args)


def test_cte_deve_gerar_ide_partes_prestacao_e_carga():
    raiz, chave = C.montar(_cte())
    p = "n:infCte/"
    assert raiz.find(f"{{{NSC}}}infCte").get("Id") == f"CTe{chave}" and chave[20:22] == "57"
    assert _x(raiz, p + "n:ide/n:CFOP", NSC) == "6353" and _x(raiz, p + "n:ide/n:toma3/n:toma", NSC) == "0"
    assert _x(raiz, p + "n:ide/n:UFFim", NSC) == "AC" and _x(raiz, p + "n:ide/n:indIEToma", NSC) == "1"
    assert _x(raiz, p + "n:rem/n:xFant", NSC) == "REM" and _x(raiz, p + "n:rem/n:email", NSC) == "r@x.com"
    assert _x(raiz, p + "n:dest/n:IE", NSC) is None                       # ISENTO não vira IE numérico
    assert _x(raiz, p + "n:vPrest/n:vTPrest", NSC) == "1000.00"
    assert _x(raiz, p + "n:vPrest/n:Comp[2]/n:xNome", NSC) == "Pedagio nome mu"
    assert _x(raiz, p + "n:imp/n:ICMS/n:ICMS00/n:vICMS", NSC) == "120.00"
    assert _x(raiz, p + "n:imp/n:ICMS/n:ICMS00/n:pICMS", NSC) == "12.00"
    assert _x(raiz, p + "n:infCTeNorm/n:infCarga/n:infQ/n:qCarga", NSC) == "820.5000"
    assert [e.text for e in raiz.xpath("//n:infDoc/n:infNFe/n:chave", namespaces={"n": NSC})] == [CH1, CH2]
    assert _x(raiz, p + "n:infCTeNorm/n:infModal/n:rodo/n:RNTRC", NSC) == "12345678"


def test_cte_icms_simples_e_isento():
    raiz, _ = C.montar(_cte(icms={"simples": True}))
    assert _x(raiz, "n:infCte/n:imp/n:ICMS/n:ICMSSN/n:indSN", NSC) == "1"
    raiz2, _ = C.montar(_cte(icms={"cst": "41"}))
    assert _x(raiz2, "n:infCte/n:imp/n:ICMS/n:ICMS45/n:CST", NSC) == "41"


def test_cte_ibscbs_gera_grupo_com_reducao():
    ib = calcular_ibscbs(D("1000"), D("0.1"), D("0"), D("0.9"), cst="200", c_class_trib="200003", red_aliq=D("50"))
    raiz, _ = C.montar(_cte(ibscbs=ib))
    assert _x(raiz, "n:infCte/n:imp/n:IBSCBS/n:gIBSCBS/n:gCBS/n:gRed/n:pRedAliq", NSC) == "50.00"
    assert _x(raiz, "n:infCte/n:imp/n:IBSCBS/n:gIBSCBS/n:vIBS", NSC) == "0.50"


def test_cte_tomador_terceiro_gera_toma4_com_endereco():
    outro = C.Parte("55666777000199", "TERCEIRO", _cend(), ie="1", email="t@x.com", fone="69911112222")
    raiz, _ = C.montar(_cte(tomador=4, tomador_outro=outro))
    assert _x(raiz, "n:infCte/n:ide/n:toma4/n:toma", NSC) == "4" and _x(raiz, "n:infCte/n:ide/n:toma4/n:email", NSC) == "t@x.com"
    assert _x(raiz, "n:infCte/n:ide/n:toma4/n:enderToma/n:UF", NSC) == "RO"


def test_cte_expedidor_e_recebedor_e_observacao():
    exp = C.Parte("55666777000199", "EXP", _cend(), ie="1")
    rec = C.Parte("55666777000138", "REC", _cend(), ie="1")
    raiz, _ = C.montar(_cte(expedidor=exp, recebedor=rec, observacao="obs", autorizados=["11222333000181"]))
    assert _x(raiz, "n:infCte/n:exped/n:xNome", NSC) == "EXP" and _x(raiz, "n:infCte/n:receb/n:xNome", NSC) == "REC"
    assert _x(raiz, "n:infCte/n:compl/n:xObs", NSC) == "obs" and _x(raiz, "n:infCte/n:autXML/n:CNPJ", NSC) == "11222333000181"


@pytest.mark.parametrize("ajuste, exc, trecho", [
    (dict(modal="02"), NotImplementedError, "rodoviário"),
    (dict(tp_cte=1), NotImplementedError, "rodoviário"),
    (dict(tp_serv=1), NotImplementedError, "rodoviário"),
    (dict(tomador=9), ValueError, "tomador inválido"),
    (dict(tomador=4), ValueError, "tomador terceiro"),
    (dict(tomador=1), ValueError, "expedidor/recebedor"),
    (dict(tomador=2), ValueError, "expedidor/recebedor"),
    (dict(chaves_nfe=[]), ValueError, "NF-e"),
    (dict(chaves_nfe=[CH1, CH1]), ValueError, "repetida"),
    (dict(chaves_nfe=["1" * 43]), ValueError, "inválida"),
    (dict(rntrc="1234567"), ValueError, "RNTRC"),
    (dict(valor_prestacao=D("0")), ValueError, "maiores que zero"),
    (dict(carga_valor=D("-5")), ValueError, "maiores que zero"),
    (dict(carga_peso=D("0")), ValueError, "maiores que zero"),
    (dict(cfop="635"), ValueError, "CFOP"),
    (dict(icms={"cst": "20"}), NotImplementedError, "ICMS"),
])
def test_cte_entrada_invalida_nao_gera_xml(ajuste, exc, trecho):
    with pytest.raises(exc, match=trecho):
        C.montar(_cte(**ajuste))


def test_cte_assinado_e_valido_no_xsd_oficial(assinador_qa):
    xsd._schema.cache_clear()
    if xsd.faltando("cte"):
        pytest.skip("XSD oficiais do CT-e não instalados")
    raiz, chave = C.montar(_cte())
    C.inf_cte_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/cte/qrCode", chave, 2)
    CT.assinar_cte(raiz, assinador_qa, em=HOJE)
    xsd.validar(raiz, "cte", "cte", em=HOJE)


# =========================================================================== NFS-e Nacional (DPS)
NSN = N.NS


def _dps(**kw):
    prest = N.Pessoa("12345678000195", "PRESTADORA LTDA", "1100205", "76800-000", "RUA A", "", "CENTRO", im="123",
                     fone="(69) 9999-9999", email="p@x.com")
    toma = N.Pessoa("98765432000110", "TOMADOR LTDA", "1100205", "76800000", "RUA B", "10", "BAIRRO", complemento="AP 1")
    serv = N.Servico("010101", "Servico de analise", D("1234.567"), "1100205", codigo_tributacao_municipal="001",
                     nbs="115090000")
    args = dict(prestador=prest, servico=serv, numero=9, tomador=toma, emissao=dt.datetime(2026, 11, 20, 9, tzinfo=FUSO))
    args.update(kw)
    return N.DPS(**args)


def test_id_da_dps_tem_45_posicoes_cpf_e_cnpj():
    cnpj = N.id_dps("1100205", "12345678000195", 1, 9)
    assert len(cnpj) == 45 and cnpj[10] == "2"
    cpf = N.id_dps("1100205", "12345678909", 1, 9)
    assert len(cpf) == 45 and cpf[10] == "1" and cpf[11:25] == "00012345678909"


def test_dps_deve_gerar_prestador_tomador_servico_e_valor_arredondado():
    raiz, ident = N.montar(_dps())
    p = "n:infDPS/"
    assert raiz.get("versao") == "1.01" and raiz.find(f"{{{NSN}}}infDPS").get("Id") == ident
    assert _x(raiz, p + "n:prest/n:CNPJ", NSN) == "12345678000195"
    assert _x(raiz, p + "n:prest/n:end/n:endNac/n:CEP", NSN) == "76800000"
    assert _x(raiz, p + "n:prest/n:end/n:nro", NSN) == "S/N" and _x(raiz, p + "n:prest/n:xNome", NSN) is None
    assert _x(raiz, p + "n:prest/n:regTrib/n:opSimpNac", NSN) == "1" and _x(raiz, p + "n:toma/n:xNome", NSN) == "TOMADOR LTDA"
    assert _x(raiz, p + "n:toma/n:end/n:xCpl", NSN) == "AP 1"
    assert _x(raiz, p + "n:serv/n:cServ/n:cTribNac", NSN) == "010101" and _x(raiz, p + "n:serv/n:cServ/n:cNBS", NSN) == "115090000"
    assert _x(raiz, p + "n:valores/n:vServPrest/n:vServ", NSN) == "1234.57"
    assert _x(raiz, p + "n:dCompet", NSN) == "2026-11-20" and _x(raiz, p + "n:cLocEmi", NSN) == "1100205"


def test_dps_com_aliquota_competencia_e_informacao_complementar():
    raiz, _ = N.montar(_dps(aliquota_issqn=D("2.5"), competencia=dt.date(2026, 10, 1), info_complementar="Obs",
                            op_simp_nac=3, reg_ap_trib_sn=1, tp_ret_issqn=2, municipio_emissor="1200401", tomador=None))
    p = "n:infDPS/"
    assert _x(raiz, p + "n:valores/n:trib/n:tribMun/n:pAliq", NSN) == "2.50" and _x(raiz, p + "n:dCompet", NSN) == "2026-10-01"
    assert _x(raiz, p + "n:serv/n:infoCompl/n:xInfComp", NSN) == "Obs"
    assert _x(raiz, p + "n:prest/n:regTrib/n:regApTribSN", NSN) == "1"
    assert _x(raiz, p + "n:valores/n:trib/n:tribMun/n:tpRetISSQN", NSN) == "2" and _x(raiz, p + "n:toma", NSN) is None
    assert _x(raiz, p + "n:cLocEmi", NSN) == "1200401"


def test_dps_tomador_cpf_usa_tag_cpf():
    toma = N.Pessoa("12345678909", "PESSOA FISICA")
    raiz, _ = N.montar(_dps(tomador=toma))
    assert _x(raiz, "n:infDPS/n:toma/n:CPF", NSN) == "12345678909" and _x(raiz, "n:infDPS/n:toma/n:end", NSN) is None


@pytest.mark.parametrize("trib", [0, 5, 9])
def test_dps_trib_issqn_fora_de_1_a_4_nao_e_suportado(trib):
    with pytest.raises(NotImplementedError, match="tribISSQN"):
        N.montar(_dps(trib_issqn=trib))


@pytest.mark.parametrize("trib", [1, 2, 3, 4])
def test_dps_trib_issqn_validos(trib):
    raiz, _ = N.montar(_dps(trib_issqn=trib))
    assert _x(raiz, "n:infDPS/n:valores/n:trib/n:tribMun/n:tribISSQN", NSN) == str(trib)


def test_dps_valor_zero_gera_vserv_zero():
    raiz, _ = N.montar(_dps(servico=N.Servico("010101", "x", D("0"), "1100205")))
    assert _x(raiz, "n:infDPS/n:valores/n:vServPrest/n:vServ", NSN) == "0.00"


def test_dps_dinheiro_aceita_texto_e_arredonda_para_cima_no_meio():
    assert N.dinheiro("2.345") == "2.35" and N.dinheiro(D("0.004")) == "0.00"
