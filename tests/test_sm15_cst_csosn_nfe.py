"""SM-15 (t61u): rejeição 590 — emitente do Simples (CRT 1/2/4) só emite CSOSN, qualquer que seja a origem do item."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from lxml import etree

from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import nfe_devolucao as ND
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.orm import Filter
from tests.test_sm14_vinculo_cfop_nfe import _impostos_na_linha
from tests.test_devolucao_modulos import _linha
from tests.test_fiscal_nfe import assinador  # noqa: F401

NS = "{http://www.portalfiscal.inf.br/nfe}"
EM = dt.datetime(2026, 11, 26, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


# ---------------------------------------------------------------- builder: tabela central por CRT do emitente
@pytest.mark.parametrize("crt", [1, 2, 4])
def test_builder_simples_converte_cst_em_csosn(crt):
    g = {"cst": "00", "orig": "0", "base": D("100"), "aliquota": D("19.5"), "valor": D("19.5")}
    assert B.icms_do_regime(g, crt)["cst"] == "102"
    assert B.icms_do_regime({"cst": "60", "orig": "0"}, crt)["cst"] == "500"
    assert B.icms_do_regime({"cst": "40", "orig": "0"}, crt)["cst"] == "400"
    assert B.icms_do_regime({"cst": "102", "orig": "0"}, crt)["cst"] == "102"          # já é CSOSN: não mexe
    assert g["cst"] == "00"                                                              # não altera o dict de entrada


def test_builder_regime_normal_converte_csosn_em_cst_e_nao_inventa_icms():
    assert B.icms_do_regime({"cst": "500", "orig": "0"}, 3)["cst"] == "60"
    assert B.icms_do_regime({"cst": "400", "orig": "0"}, 3)["cst"] == "40"
    assert B.icms_do_regime({"cst": "00", "orig": "0", "base": D("10"), "aliquota": D("18"), "valor": D("1.8")}, 3)["cst"] == "00"
    # 102 sem valor de ICMS na origem não vira CST 00 sem base: sai 41
    assert B.icms_do_regime({"cst": "102", "orig": "0"}, 3)["cst"] == "41"
    with pytest.raises(ValueError, match="equivalência"):
        B.icms_do_regime({"cst": "53", "orig": "0"}, 1)


def test_grupos_csosn_do_xml_e_totais_do_900():
    pai = etree.Element(NS + "imposto", nsmap={None: NS[1:-1]})
    B._icms(pai, {"cst": "900", "orig": "0", "base": D("252.40"), "aliquota": D("19.5"), "valor": D("49.22"),
                  "st_base": D("300"), "st_aliquota": D("18"), "st_valor": D("54")})
    x = etree.tostring(pai, encoding="unicode")
    for t in ("<ICMSSN900>", "<CSOSN>900</CSOSN>", "<vBC>252.40</vBC>", "<pICMS>19.50</pICMS>", "<vICMS>49.22</vICMS>",
              "<vBCST>300.00</vBCST>", "<pICMSST>18.00</pICMSST>", "<vICMSST>54.00</vICMSST>"):
        assert t in x, (t, x)
    pai = etree.Element(NS + "imposto", nsmap={None: NS[1:-1]})
    B._icms(pai, {"cst": "500", "orig": "0", "base_st_retido": D("10"), "aliquota_st": D("18"),
                  "valor_st_retido": D("1.8"), "valor_substituto": D("0")})
    assert "<vICMSSTRet>1.80</vICMSSTRet>" in etree.tostring(pai, encoding="unicode")


# ---------------------------------------------------------------- devolução: CSOSN 900 só na compra do Simples
def _ln(**kw):
    base = dict(cst_icms="00", icms_base=D("252.40"), icms_aliquota=D("19.5"), icms_valor=D("49.22"),
                icms_st_valor=D("0"), icms_st_base=D("0"), icms_st_aliquota=D("0"), icms_reducao_base=D("0"))
    base.update(kw)
    return SimpleNamespace(**base)


def test_devolucao_de_compra_do_simples_usa_900_com_valores_da_origem():
    out = ND._icms_da_linha(_ln(), {"origem_mercadoria": "0"}, 1, "compra")
    assert out["cst"] == "900" and out["base"] == D("252.40") and out["aliquota"] == D("19.5") and out["valor"] == D("49.22")
    st = ND._icms_da_linha(_ln(cst_icms="10", icms_st_base=D("300"), icms_st_valor=D("54"), icms_st_aliquota=D("18")),
                           {}, 4, "compra")
    assert st["cst"] == "900" and st["st_base"] == D("300") and st["st_valor"] == D("54") and st["st_aliquota"] == D("18")
    # ST já retida na origem (60) vira 500, não 900; sem ICMS na origem (40) segue a conversão
    assert B.icms_do_regime(ND._icms_da_linha(_ln(cst_icms="60", icms_valor=D("0"), icms_base=D("0")), {}, 1, "compra"), 1)["cst"] == "500"
    assert B.icms_do_regime(ND._icms_da_linha(_ln(cst_icms="40", icms_valor=D("0"), icms_base=D("0")), {}, 1, "compra"), 1)["cst"] == "400"


def test_devolucao_de_venda_do_simples_e_regime_normal_mantem_a_conversao():
    venda = ND._icms_da_linha(_ln(), {}, 1, "venda")
    assert venda["cst"] == "00" and B.icms_do_regime(venda, 1)["cst"] == "102"
    normal_compra = ND._icms_da_linha(_ln(), {}, 3, "compra")
    assert normal_compra["cst"] == "00" and normal_compra["valor"] == D("49.22")


# ---------------------------------------------------------------- PIS/COFINS do Simples na devolução (t63u)
@pytest.mark.parametrize("crt", [1, 2, 4])
def test_pis_cofins_da_devolucao_do_simples_saem_cst_49_zerados(crt):
    ln = SimpleNamespace(cst_pis="01", pis_base=D("203.18"), pis_aliquota=D("1.65"), pis_valor=D("3.35"),
                         cst_cofins="01", cofins_base=D("203.18"), cofins_aliquota=D("7.6"), cofins_valor=D("15.44"))
    for tributo in ("pis", "cofins"):
        g = ND._pis_cofins_da_linha(ln, tributo, {}, crt)
        assert g == {"cst": "49", "base": D("0"), "aliquota": D("0"), "valor": D("0")}
        tela = ND._pis_cofins_exibido(ln, tributo, crt)
        assert tela["cst"] == "49" and tela["valor"] == D("0")
    normal = ND._pis_cofins_da_linha(ln, "pis", {}, 3)
    assert normal["cst"] == "01" and normal["valor"] == D("3.35")
    assert ND._pis_cofins_exibido(ln, "cofins", 3)["valor"] == D("15.44")


def _confere_pis_cofins_49(xml):
    for t in ("PIS", "COFINS"):
        grupos = xml.split("<" + t + ">")[1:]
        assert grupos
        for g in grupos:
            g = g.split("</" + t + ">")[0]
            assert "<" + t + "Outr>" in g and "<CST>49</CST>" in g
            assert "<vBC>0.00</vBC>" in g and "<v" + t + ">0.00</v" + t + ">" in g
    assert "<vPIS>0.00</vPIS>" in xml and "<vCOFINS>0.00</vCOFINS>" in xml


# ---------------------------------------------------------------- nota completa, XSD oficial
def _empresa_simples(env, regime="simples"):
    env.conn.execute("UPDATE core_company SET regime_tributario=%s, fiscal_emite_nfe=true WHERE id=%s",
                     (regime, env.company_id))
    assert env.conn.execute("SELECT crt FROM core_company WHERE id=%s", (env.company_id,)).fetchone()[0] in (1, 2, 4)


def _xml_da_devolucao(env, dev, assinador, numero=9):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T, validator as V
    from tests.test_fiscal_nfe import HOJE

    nf = ND.montar_nota_da_devolucao(env, dev.id, serie=1, numero=numero, emissao=EM)
    nf.ambiente = 2
    nfe, _ch = B.montar(nf)
    T.assinar_nfe(nfe, assinador, em=HOJE)
    V.validar_nfe(nfe, modelo=55, em=HOJE)
    return nf, etree.tostring(nfe, encoding="unicode")


def test_nfe_de_devolucao_de_venda_do_simples_sai_csosn_102_e_valida_no_xsd(make_env, assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
    from tests.test_fiscal_faturamento import preparar

    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")
    with make_env("A") as env:
        ped, _prod = preparar(env, crt_normal=False)
        _empresa_simples(env)
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        lid = _linha(env, fat)
        _impostos_na_linha(env, lid, cfop="5102", cst_icms="00", icms_base=D("100"), icms_aliquota=D("17.5"),
                           icms_valor=D("17.50"), pis_valor=D("1.65"), cofins_valor=D("7.60"),
                           pis_base=D("100"), pis_aliquota=D("1.65"), cofins_base=D("100"), cofins_aliquota=D("7.6"))
        env["fiscal.emitido"].create({
            "company_id": env.company_id, "documento": "nfe", "chave": "1" * 44, "modelo": 55, "ambiente": 2,
            "serie": 1, "numero": 1515, "situacao": "autorizada",
            "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        dev = DV.devolver(env, fat.id, {lid: "1"}, "Devolução para conferir a NF-e")
        nf, xml = _xml_da_devolucao(env, dev, assinador)
        assert "<CRT>1</CRT>" in xml and "<CSOSN>102</CSOSN>" in xml
        assert "<ICMS00>" not in xml and "<CST>00</CST>" not in xml.split("<PIS>")[0].split("<ICMS>")[1]
        assert "<vBC>0.00</vBC>" in xml                                   # total do ICMS: 102 não tem base
        _confere_pis_cofins_49(xml)


def test_nfe_de_devolucao_de_compra_do_simples_sai_csosn_900_proporcional_e_valida_no_xsd(make_env, assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
    from tests.test_devolucao_modulos import _compra_com_credito
    from tests.test_fiscal_faturamento import preparar

    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")
    with make_env("A") as env:
        nota, fat, item, orig = _compra_com_credito(env)
        dev = DV.devolver(env, fat.id, {item["linha_id"]: str(item["faturado"] / 2)}, "Mercadoria com defeito")
        assert dev.tipo == "devolucao_compra"
        ln = next(i for i in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id)) if i.tipo_linha == "produto")
        _impostos_na_linha(env, ln.id, cst_icms="00", icms_base=D("50"), icms_aliquota=D("18"), icms_valor=D("9.00"))
        # o emitente passa a ser do Simples (a nota de origem do fornecedor segue em CST 00)
        env.conn.execute("UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho', "
                         "inscricao_estadual='00000000000000', cnpj='12345678000195', logradouro='RUA TESTE', numero='100', "
                         "bairro='CENTRO', cep='76800000' WHERE id=%s", (env.company_id,))
        env["core.parceiro"].browse([dev.parceiro_id]).write({
            "estado": "RO", "municipio_ibge": "1100205", "cidade": "Porto Velho", "logradouro": "RUA B", "numero": "5",
            "bairro": "CENTRO", "cep": "76800000"})
        _empresa_simples(env)
        _nf, xml = _xml_da_devolucao(env, dev, assinador)
        icms = xml.split("<ICMS>")[1].split("</ICMS>")[0]
        assert "<ICMSSN900>" in icms and "<CSOSN>900</CSOSN>" in icms
        assert "<vBC>50.00</vBC>" in icms and "<pICMS>18.00</pICMS>" in icms and "<vICMS>9.00</vICMS>" in icms
        assert "<CST>00</CST>" not in icms
        _confere_pis_cofins_49(xml)
