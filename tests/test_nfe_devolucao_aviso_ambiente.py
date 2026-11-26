"""Aviso 267 (homologação x chave de produção) e totais da NF-e de devolução."""
from types import SimpleNamespace
from decimal import Decimal

from mooduo.addons.mooduo_fatura.nfe_devolucao import (
    aviso_refnfe_de_ambientes,
    chave_nfe_valida,
    totais_da_nota,
)

CHAVE_PROD = "11261000735882000133550010008326991342341419"


def test_chave_referenciada_do_italo_tem_digito_verificador_ok():
    assert chave_nfe_valida(CHAVE_PROD)
    assert not chave_nfe_valida(CHAVE_PROD[:-1] + "0")
    assert not chave_nfe_valida("123")


def test_aviso_267_quando_homologacao_referencia_chave_de_producao():
    av = aviso_refnfe_de_ambientes(2, 1, CHAVE_PROD, chave_ok=True)
    assert av is not None
    assert av["codigo"] == "267"
    assert av["chave"] == CHAVE_PROD
    assert av["origem_tpamb"] == 1
    assert av["emissao_tpamb"] == 2
    assert "267" in av["texto"]
    assert "homologação" in av["texto"].lower() or "homologacao" in av["texto"].lower()
    assert "produção" in av["texto"] or "producao" in av["texto"].lower()


def test_sem_aviso_quando_ambientes_coincidem():
    assert aviso_refnfe_de_ambientes(2, 2, CHAVE_PROD, chave_ok=True) is None
    assert aviso_refnfe_de_ambientes(1, 1, CHAVE_PROD, chave_ok=True) is None


def test_aviso_quando_chave_tem_dv_invalido():
    av = aviso_refnfe_de_ambientes(2, 1, CHAVE_PROD, chave_ok=False)
    assert av is not None
    assert av["codigo"] == "chave"
    assert "dígito verificador" in av["texto"] or "digito verificador" in av["texto"]


def test_aviso_homologacao_sem_tpamb_conhecido():
    av = aviso_refnfe_de_ambientes(2, None, CHAVE_PROD, chave_ok=True)
    assert av is not None
    assert av["codigo"] == "267"


def test_totais_da_nota_somam_icms_st_ipi_pis_e_vnf():
    it = SimpleNamespace(
        quantidade=Decimal("2"),
        valor_unitario=Decimal("10"),
        valor_produto=Decimal("20.00"),
        frete=Decimal("1.00"),
        seguro=0,
        desconto=Decimal("0.50"),
        outras=0,
        icms={"cst": "900", "base": Decimal("20.00"), "valor": Decimal("3.60"),
              "st_base": Decimal("4.00"), "st_valor": Decimal("0.80")},
        ipi={"valor": Decimal("1.00")},
        pis={"cst": "49", "valor": 0},
        cofins={"cst": "49", "valor": 0},
    )
    tot = totais_da_nota(SimpleNamespace(itens=[it]))
    assert tot["vProd"] == Decimal("20.00")
    assert tot["vFrete"] == Decimal("1.00")
    assert tot["vDesc"] == Decimal("0.50")
    assert tot["vBC"] == Decimal("20.00")
    assert tot["vICMS"] == Decimal("3.60")
    assert tot["vBCST"] == Decimal("4.00")
    assert tot["vST"] == Decimal("0.80")
    assert tot["vIPI"] == Decimal("1.00")
    assert tot["vPIS"] == 0
    assert tot["vCOFINS"] == 0
    assert tot["vNF"] == Decimal("20.50")  # vProd + frete - desc (mesmo critério do XML)
    assert "R$" in tot["fmt"]["vNF"]
