"""CST ↔ CSOSN: tabela de equivalência, ajuste ao regime, reaplicação, mudança de regime e emissão."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.produto antes do catálogo estendê-lo)
from mooduo.addons.mooduo_catalogo import cst_csosn as C
from mooduo.addons.mooduo_catalogo import models as M
from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.orm import Filter


# ------------------------------------------------------------------ tabela
@pytest.mark.parametrize("cst, csosn", [
    ("00", "102"), ("20", "102"), ("40", "400"), ("41", "300"), ("50", "400"),
    ("51", "900"), ("60", "500"), ("61", "500"), ("10", "202"), ("70", "202"),
    ("30", "203"), ("90", "900"),
])
def test_equivalencia_ida_e_volta_sem_credito(cst, csosn):
    assert C.para_csosn(cst) == csosn
    # 20 volta para 00 (não há CST de redução no caminho inverso a partir de 102)
    if cst == "20":
        assert C.para_cst(csosn) == "00"
    elif cst == "61":
        assert C.para_cst(csosn) == "60"
    elif cst == "70":
        assert C.para_cst(csosn) == "10"
    elif cst == "50":
        assert C.para_cst(csosn) == "40"
    elif cst == "51":
        assert C.para_cst(csosn) == "90"
    else:
        assert C.para_cst(csosn) == cst


def test_ancora_00_e_102():
    assert C.alinhar_cst_csosn("00", "simples") == "102"
    assert C.alinhar_cst_csosn("102", "normal") == "00"
    assert C.alinhar_cst_csosn("102", 1) == "102"
    assert C.alinhar_cst_csosn("00", 3) == "00"


def test_credito_vira_101_e_201():
    assert C.para_csosn("00", credito=True) == "101"
    assert C.para_csosn("10", credito=True) == "201"
    assert C.para_cst("101") == "00"
    assert C.para_cst("201") == "10"


def test_ja_na_familia_nao_muda():
    assert C.alinhar_cst_csosn("102", "simples") == "102"
    assert C.alinhar_cst_csosn("400", 1) == "400"
    assert C.alinhar_cst_csosn("60", "normal") == "60"


def test_sem_equivalencia_devolve_none():
    assert C.para_csosn("02") is None
    assert C.para_csosn("15") is None
    assert C.alinhar_cst_csosn("02", "simples") is None
    assert C.alinhar_cst_csosn("", "simples") == ""


def test_103_e_mei_usam_o_mesmo_grupo():
    assert C.alinhar_cst_csosn("103", "normal") == "00"
    assert C.grupo_regime("mei") == "simples"
    assert C.grupo_regime(4) == "simples"
    assert C.grupo_regime(2) == "simples"


# ------------------------------------------------------------------ ajuste ao regime (PIS continua e ICMS entra)
def test_ajustar_ao_regime_converte_00_em_102_no_simples_e_nao_altera_a_entrada():
    vals = {"icms_cst_csosn": "00", "pis_cst_saida": "01", "pis_percentual_saida": D("1.65")}
    out = M.ajustar_ao_regime(vals, "simples")
    assert out["icms_cst_csosn"] == "102"
    assert out["pis_cst_saida"] == "99"
    assert vals["icms_cst_csosn"] == "00"


def test_ajustar_ao_regime_converte_102_em_00_no_normal():
    out = M.ajustar_ao_regime({"icms_cst_csosn": "102"}, "normal")
    assert out["icms_cst_csosn"] == "00"


# ------------------------------------------------------------------ cadastro e reaplicação
def _ncm(env, codigo="99887766"):
    n = env["fiscal.ncm"].search(Filter.eq("codigo", codigo), limit=1)
    return n or env["fiscal.ncm"].create({"codigo": codigo, "descricao": "QA CST/CSOSN"})


def test_produto_do_simples_grava_csosn_ao_receber_cst(make_env):
    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"regime_tributario": "simples"})
        p = env["core.produto"].create({"sku": "CST-P1", "nome": "Racao", "icms_cst_csosn": "00"})
        assert p.icms_cst_csosn == "102"
        p.write({"icms_cst_csosn": "60"})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "500"


def test_trocar_empresa_do_produto_converte_o_codigo(make_env):
    with make_env("A", allowed="AB") as env:
        env["core.company"].browse([env.company_id]).write({"regime_tributario": "simples"})
        outra = env["core.company"].search(Filter.ne("id", env.company_id), limit=1)
        outra.write({"regime_tributario": "normal"})
        p = env["core.produto"].create({"sku": "CST-P2", "nome": "Item", "icms_cst_csosn": "00",
                                        "company_id": env.company_id})
        assert p.icms_cst_csosn == "102"
        p.write({"company_id": outra.id})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "00"


def test_reaplicar_converte_conforme_o_regime_da_empresa_do_produto(make_env):
    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"regime_tributario": "simples"})
        n = _ncm(env)
        env["fiscal.tributacao"].create({
            "ncm_id": n.id, "uf": "RO", "icms_cst_csosn": "00", "icms_aliquota": "19,5",
            "cfop_saida": "5102", "cfop_entrada": "1102"})
        # a empresa de teste do seed pode não ser RO; força a UF da empresa
        env["core.company"].browse([env.company_id]).write({"uf": "RO", "regime_tributario": "simples"})
        p = env["core.produto"].create({"sku": "CST-P3", "nome": "Item NCM", "ncm_id": n.id,
                                        "company_id": env.company_id})
        assert p.icms_cst_csosn == "102"
        # regra-fonte permanece CST 00; reaplicar de novo continua 102 no produto
        n.write({"descricao": n.descricao or "QA CST/CSOSN"})
        env["fiscal.tributacao"].search(Filter.eq("ncm_id", n.id), limit=1).write({"icms_aliquota": "19,5"})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "102"
        fonte = env["fiscal.tributacao"].search(Filter.eq("ncm_id", n.id), limit=1)
        assert fonte.icms_cst_csosn == "00"


def test_mudar_regime_da_empresa_converte_os_produtos(make_env):
    with make_env("A") as env:
        emp = env["core.company"].browse([env.company_id])
        emp.write({"regime_tributario": "simples"})
        p = env["core.produto"].create({"sku": "CST-P4", "nome": "Item", "icms_cst_csosn": "00",
                                        "company_id": env.company_id})
        assert p.icms_cst_csosn == "102"
        emp.write({"regime_tributario": "normal"})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "00"
        emp.write({"regime_tributario": "simples"})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "102"


def test_codigo_sem_equivalencia_trava_com_mensagem_clara(make_env):
    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"regime_tributario": "simples"})
        with pytest.raises(ValueError, match="Não há equivalência cadastrada"):
            env["core.produto"].create({"sku": "CST-P5", "nome": "Combustivel", "icms_cst_csosn": "02"})


def test_emissao_no_simples_converte_00_em_102(make_env):
    with make_env("A") as env:
        env.conn.execute(
            "UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho', "
            "regime_tributario='simples', inscricao_estadual='00000000000000', cnpj='12345678000195', "
            "logradouro='RUA TESTE', numero='100', bairro='CENTRO', cep='76800000' WHERE id=%s",
            (env.company_id,))
        n = _ncm(env, "84713012")
        p = env["core.produto"].create({
            "sku": "CST-NF", "nome": "Notebook", "uom": "un", "ncm_id": n.id, "origem_mercadoria": "0",
            "cfop_saida": "5102", "icms_cst_csosn": "00", "icms_aliquota": "19,5",
            "pis_cst_saida": "99", "cofins_cst_saida": "99"})
        # o gancho já converteu no create; força CST 00 por SQL para testar a emissão
        env.conn.execute("UPDATE core_produto SET icms_cst_csosn='00' WHERE id=%s", (p.id,))
        cli = env["core.parceiro"].create({
            "nome": "Cliente SA", "cpf_cnpj": "98765432000198", "tipo_pessoa": "juridica",
            "inscricao_estadual": "123456", "estado": "RO", "municipio_ibge": "1100205",
            "logradouro": "RUA B", "numero": "5", "bairro": "CENTRO", "cidade": "Porto Velho",
            "cep": "76800000"})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": p.id, "descricao": "Notebook", "quantidade": D("1"), "preco_unitario": D("10")})]})
        nf = FT.montar_nota_da_venda(env, ped.id)
        assert nf.emitente.crt == 1
        assert nf.itens[0].icms["cst"] == "102"
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "102"
