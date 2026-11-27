"""Devolução sem NF-e vinculada: cálculo proporcional, NFref e avisos da SEFAZ."""
from decimal import Decimal
from datetime import date

from mooduo.addons.mooduo_fatura.origem_manual import (
    aviso_nfref,
    calcular_tributos_devolucao,
    refs_para_nfe,
)


def test_calcula_icms_st_ipi_proporcionais_a_quantidade_devolvida():
    # origem: 10 un, BC 1000, 18%, ST base 1300 aliq 18% MVA 30, IPI 5% sobre 1000
    tot = calcular_tributos_devolucao({
        "origem_icms_base": Decimal("1000.00"),
        "origem_icms_aliquota": Decimal("18"),
        "origem_icms_st_base": Decimal("1300.00"),
        "origem_icms_st_aliquota": Decimal("18"),
        "origem_mva": Decimal("30"),
        "origem_ipi_base": Decimal("1000.00"),
        "origem_ipi_aliquota": Decimal("5"),
        "origem_pis_aliquota": Decimal("1.65"),
        "origem_pis_base": Decimal("1000.00"),
        "origem_cofins_aliquota": Decimal("7.6"),
        "origem_cofins_base": Decimal("1000.00"),
    }, Decimal("4"), Decimal("10"), preco_unitario=Decimal("100"))
    assert tot["icms_base"] == Decimal("400.00")
    assert tot["icms_valor"] == Decimal("72.00")
    assert tot["icms_st_base"] == Decimal("520.00")
    # 520 * 18% - 72 = 21.60
    assert tot["icms_st_valor"] == Decimal("21.60")
    assert tot["ipi_base"] == Decimal("400.00")
    assert tot["ipi_valor"] == Decimal("20.00")
    assert tot["pis_valor"] == Decimal("6.60")
    assert tot["cofins_valor"] == Decimal("30.40")


def test_sem_base_usa_valor_do_item_e_aliquota():
    tot = calcular_tributos_devolucao(
        {"origem_icms_aliquota": Decimal("12")},
        Decimal("2"), Decimal("2"), preco_unitario=Decimal("50"),
    )
    assert tot["icms_base"] == Decimal("100.00")
    assert tot["icms_valor"] == Decimal("12.00")


def test_mva_monta_base_st_quando_vbcst_nao_informada():
    tot = calcular_tributos_devolucao({
        "origem_icms_base": Decimal("100"),
        "origem_icms_aliquota": Decimal("18"),
        "origem_mva": Decimal("30"),
        "origem_icms_st_aliquota": Decimal("18"),
    }, Decimal("1"), Decimal("1"))
    assert tot["icms_st_base"] == Decimal("130.00")
    assert tot["icms_st_valor"] == Decimal("5.40")  # 23.40 - 18


def test_chave_44_vai_para_refnfe_e_nao_gera_refnf():
    refs = refs_para_nfe({
        "chave_referenciada": "11261000735882000133550010008326991342341419",
        "origem_modelo": "55", "origem_serie": "1", "origem_numero": "1",
        "origem_cnpj": "00735882000133", "origem_uf": "RO",
        "origem_emissao": date(2026, 10, 7),
    })
    assert refs["chaves"] == ["11261000735882000133550010008326991342341419"]
    assert refs["refnf"] == []


def test_nf_papel_01_gera_refnf_com_cuf_aamm_cnpj():
    refs = refs_para_nfe({
        "origem_modelo": "01", "origem_serie": "1", "origem_numero": "123",
        "origem_cnpj": "18.483.991/0001-76", "origem_uf": "RO",
        "origem_emissao": date(2026, 9, 15),
    })
    assert refs["chaves"] == []
    assert len(refs["refnf"]) == 1
    r = refs["refnf"][0]
    assert r["cuf"] == "11" and r["aamm"] == "2609"
    assert r["cnpj"] == "18483991000176" and r["mod"] == "01"
    assert r["serie"] == "1" and r["numero"] == "123"


def test_modelo_55_sem_chave_nao_emite_refnf_invalido():
    refs = refs_para_nfe({
        "origem_modelo": "55", "origem_serie": "1", "origem_numero": "832699",
        "origem_cnpj": "00735882000133", "origem_uf": "RO",
        "origem_emissao": date(2026, 10, 7),
    })
    assert refs["chaves"] == []
    assert refs["refnf"] == []
    av = aviso_nfref({"origem_modelo": "55"})
    assert av is not None
    assert av["codigo"] == "refnfe"
    assert "44" in av["texto"]


def test_aviso_ausente_quando_ha_chave_ou_refnf():
    assert aviso_nfref({"chave_referenciada": "11261000735882000133550010008326991342341419"}) is None
    assert aviso_nfref({
        "origem_modelo": "01", "origem_serie": "1", "origem_numero": "10",
        "origem_cnpj": "18483991000176", "origem_uf": "RO",
        "origem_emissao": date(2026, 1, 2),
    }) is None


def test_aviso_269_quando_nao_ha_documento_de_origem():
    av = aviso_nfref({})
    assert av is not None
    assert av["codigo"] == "269"
    assert "opcional" in av["texto"]

from mooduo.addons.mooduo_fatura.origem_manual import (
    calcular_ibscbs_item,
    csosn_devolucao_simples,
)


def test_pred_bc_reduz_base_quando_vbc_nao_informada():
    tot = calcular_tributos_devolucao(
        {"origem_icms_aliquota": Decimal("18"), "origem_icms_reducao": Decimal("10")},
        Decimal("1"), Decimal("1"), preco_unitario=Decimal("100"),
    )
    assert tot["icms_base"] == Decimal("90.00")
    assert tot["icms_valor"] == Decimal("16.20")
    assert tot["icms_reducao_base"] == Decimal("10")


def test_pred_bc_st_reduz_base_montada_pelo_mva():
    tot = calcular_tributos_devolucao({
        "origem_icms_base": Decimal("100"),
        "origem_icms_aliquota": Decimal("18"),
        "origem_mva": Decimal("30"),
        "origem_pred_bc_st": Decimal("10"),
        "origem_icms_st_aliquota": Decimal("18"),
    }, Decimal("1"), Decimal("1"))
    assert tot["icms_st_base"] == Decimal("117.00")  # 130 * 0,9
    assert tot["icms_st_valor"] == Decimal("3.06")   # 21.06 - 18


def test_ibs_uf_mun_e_cbs_com_diferimento():
    tot = calcular_ibscbs_item({
        "origem_ibs_uf_aliquota": Decimal("0.1"),
        "origem_ibs_mun_aliquota": Decimal("0.1"),
        "origem_cbs_aliquota": Decimal("0.9"),
        "origem_cbs_diferimento": Decimal("50"),
        "origem_ibs_cbs_cst": "000",
        "origem_ibs_cbs_classe": "000001",
    }, Decimal("1"), Decimal("1"), Decimal("1000"))
    assert tot["ibs_base"] == Decimal("1000")
    assert tot["ibs_uf_valor"] == Decimal("1.00")
    assert tot["ibs_mun_valor"] == Decimal("1.00")
    assert tot["cbs_valor"] == Decimal("4.50")  # 9.00 com 50% diferido
    assert tot["cbs_diferimento_valor"] == Decimal("4.50")
    assert tot["ibscbs"]["cbs"]["dif"]["p"] == Decimal("50")


def test_emissor_simples_compra_com_cst_00_vira_csosn_900():
    assert csosn_devolucao_simples("00", 1, "compra", tem_icms=True) == "900"
    assert csosn_devolucao_simples("00", 1, "compra", tem_icms=False, tem_st=False) == "900"
    assert csosn_devolucao_simples("60", 1, "compra") == "500"
    # regime normal preserva o CST 00
    assert csosn_devolucao_simples("00", 3, "compra", tem_icms=True) == "00"
