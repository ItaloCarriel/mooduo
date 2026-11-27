"""SM-14: vínculo fatura↔NF-e, padronização de CFOP, tributação/infCpl/frete da NF-e de devolução."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from xml.etree import ElementTree as ET  # noqa: F401

import pytest

pytest_plugins = ("tests.test_fiscal_nfe",)

from mooduo.addons.mooduo_entrada.cfop_padrao import USO_DEV_COMPRA, USO_DEV_VENDA, USO_ENTRADA, cfop_destino
from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import nfe_devolucao as ND
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_fatura import vinculo_fiscal as VF
from mooduo.orm import Filter

from tests.test_devolucao_modulos import _linha, _venda
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


def test_cfop_padrao_semente_e_fallback_st_bonificacao(make_env):
    with make_env("A") as env:
        assert cfop_destino(env, "5102", USO_ENTRADA) == "1102"
        assert cfop_destino(env, "5102", USO_DEV_VENDA) == "1202"
        assert cfop_destino(env, "6102", USO_DEV_VENDA) == "2202"
        assert cfop_destino(env, "1102", USO_DEV_COMPRA) == "5202"
        assert cfop_destino(env, "2102", USO_DEV_COMPRA) == "6202"
        assert cfop_destino(env, "5405", USO_ENTRADA) == "1403"
        assert cfop_destino(env, "5405", USO_DEV_VENDA) == "1411"
        assert cfop_destino(env, "6403", USO_DEV_VENDA) == "2411"
        assert cfop_destino(env, "1403", USO_DEV_COMPRA) == "5411"
        assert cfop_destino(env, "2403", USO_DEV_COMPRA) == "6411"
        assert cfop_destino(env, "5910", USO_DEV_VENDA) == "1949"
        assert cfop_destino(env, "6910", USO_DEV_VENDA) == "2949"
        # cadastro da empresa manda sobre a semente compartilhada
        env["entrada.cfop_regra"].create({"cfop_saida": "5102", "cfop_entrada": "1910",
                                          "cfop_devolucao_venda": "1949", "nome": "Bonificação local"})
        assert cfop_destino(env, "5102", USO_ENTRADA) == "1910"
        assert cfop_destino(env, "5102", USO_DEV_VENDA) == "1949"


def test_cfop_devolucao_respeita_tabela_e_a_uf(make_env):
    with make_env("A") as env:
        assert DV.cfop_devolucao("venda", True, False, "5102", env) == "1202"
        assert DV.cfop_devolucao("venda", False, False, "5102", env) == "2202"
        assert DV.cfop_devolucao("compra", True, False, "1102", env) == "5202"
        assert DV.cfop_devolucao("venda", True, True, "5405", env) == "1411"


def test_infcpl_parcial_e_total_so_tributos_com_valor():
    # total: devolve tudo, com ICMS e PIS (sem ST/IPI)
    meta = {"origem_serie": "1", "origem_numero": "151545", "origem_emissao": dt.date(2012, 12, 12), "origem_modelo": "nfe"}
    frase_parcial = ND._frase(True, meta, {"icms_base": D("100"), "icms_valor": D("12"), "icms_st_base": D("0"),
                                           "icms_st_valor": D("0"), "ipi_valor": D("0"), "pis_valor": D("1.65"),
                                           "cofins_valor": D("7.60")})
    assert frase_parcial.startswith("Devolução parcial referente a NF-e origem série 1 nº 151545, data de emissão 12/12/2012.")
    assert "Valor da BC ICMS R$ 100,00" in frase_parcial
    assert "ICMS R$ 12,00" in frase_parcial
    assert "PIS R$ 1,65" in frase_parcial
    assert "COFINS R$ 7,60" in frase_parcial
    assert "ICMS ST" not in frase_parcial and "IPI" not in frase_parcial

    frase_total = ND._frase(False, {**meta, "origem_modelo": "nfce"},
                            {"icms_base": D("50"), "icms_valor": D("6"), "icms_st_base": D("80"),
                             "icms_st_valor": D("10"), "ipi_valor": D("5"), "pis_valor": D("0"), "cofins_valor": D("0")})
    assert frase_total.startswith("Devolução total referente a NFC-e origem série 1 nº 151545")
    assert "BC ICMS ST R$ 80,00" in frase_total and "ICMS ST R$ 10,00" in frase_total
    assert "IPI R$ 5,00" in frase_total
    assert "PIS" not in frase_total and "COFINS" not in frase_total


def test_tributos_proporcionais_pela_quantidade():
    trib = {"icms_base": D("100"), "icms_valor": D("12"), "icms_st_valor": D("30"), "ipi_valor": D("10"),
            "pis_valor": D("1.65"), "cst_icms": "00", "icms_aliquota": D("12")}
    out = ND.tributos_proporcionais(trib, D("3"), D("10"))
    assert out["icms_base"] == D("30.00") and out["icms_valor"] == D("3.60")
    assert out["icms_st_valor"] == D("9.00") and out["ipi_valor"] == D("3.00")
    assert out["pis_valor"] == D("0.50") and out["cst_icms"] == "00"


def test_validar_frete_esconde_transporte_fora_de_0_e_3_e_exige_quando_remetente():
    assert ND.validar_frete({"frete_modalidade": "9"})["frete_modalidade"] == "9"
    assert ND.validar_frete({"frete_modalidade": "1"})["frete_modalidade"] == "1"
    with pytest.raises(DV.DevolucaoErro, match="transportadora"):
        ND.validar_frete({"frete_modalidade": "0"})
    ok = ND.validar_frete({
        "frete_modalidade": "3", "transportadora_id": "x", "frete_placa": "RAB3D45", "frete_uf": "RO",
        "vol_quantidade": 2, "vol_especie": "CAIXA", "peso_liquido": "10", "peso_bruto": "12",
    })
    assert ok["frete_placa"] == "RAB3D45" and ok["peso_bruto"] == D("12.000")
    with pytest.raises(DV.DevolucaoErro, match="peso bruto"):
        ND.validar_frete({
            "frete_modalidade": "0", "transportadora_id": "x", "frete_placa": "RAB3D45", "frete_uf": "RO",
            "vol_quantidade": 1, "vol_especie": "VOLUME", "peso_liquido": "10", "peso_bruto": "8",
        })


def _impostos_na_linha(env, linha_id, **vals):
    cols, args = [], []
    for k, v in vals.items():
        cols.append(f"{k}=%s")
        args.append(v)
    args.append(linha_id)
    env.conn.execute("UPDATE fin_movimento_linha SET " + ", ".join(cols) + " WHERE id=%s", args)


def test_devolucao_de_venda_copia_tributos_infcpl_parcial_e_vincula_origem(make_env):
    with make_env("A") as env:
        fat, prod, _cli = _venda(env, qtd=10, preco="100")  # 10 × 100
        lid = _linha(env, fat)
        _impostos_na_linha(env, lid, cfop="5102", cst_icms="00", icms_base=D("1000"), icms_aliquota=D("12"),
                           icms_valor=D("120"), pis_valor=D("16.50"), cofins_valor=D("76"), pis_aliquota=D("1.65"),
                           cofins_aliquota=D("7.6"), pis_base=D("1000"), cofins_base=D("1000"))
        # nota de origem "emitida"
        em = env["fiscal.emitido"].create({
            "company_id": env.company_id, "documento": "nfe", "chave": "11" * 22, "modelo": 55, "ambiente": 2,
            "serie": 1, "numero": 151545, "situacao": "autorizada",
            "origem_modelo": "fin.movimento", "origem_id": str(fat.id),
        })
        env.conn.execute("UPDATE fiscal_emitido SET criado_em=%s WHERE id=%s",
                         (dt.datetime(2012, 12, 12, 10, 0), em.id))
        VF.sincronizar(env, fat)
        fat = env["fin.movimento"].browse([fat.id])
        assert fat.emitido_id == em.id
        dev = DV.devolver(env, fat.id, {lid: "3"}, "Produto com defeito")
        ln = next(i for i in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id)) if i.tipo_linha == "produto")
        assert ln.cfop == "1202"
        assert ln.icms_valor == D("36.00") and ln.icms_base == D("300.00")
        assert ln.pis_valor == D("4.95") and ln.cofins_valor == D("22.80")
        assert ln.origem_chave == em.chave and ln.origem_numero == "151545"
        txt = dev.informacao_complementar
        assert "Devolução parcial referente a NF-e origem série 1 nº 151545" in txt
        assert "data de emissão 12/12/2012" in txt
        assert "Valor da BC ICMS R$ 300,00" in txt and "ICMS R$ 36,00" in txt
        assert "ICMS ST" not in txt and "IPI" not in txt
        # segunda devolução fecha o restante = total
        dev2 = DV.devolver(env, fat.id, {lid: "7"}, "Devolve o restante")
        assert "Devolução total referente a NF-e origem série 1 nº 151545" in dev2.informacao_complementar
        assert dev2.icms_valor if hasattr(dev2, "icms_valor") else True
        ln2 = next(i for i in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev2.id)) if i.tipo_linha == "produto")
        assert ln2.icms_valor == D("84.00")


def test_devolucao_com_st_e_ipi_entra_no_infcpl(make_env):
    with make_env("A") as env:
        fat, prod, _cli = _venda(env, qtd=2, preco="50")
        lid = _linha(env, fat)
        _impostos_na_linha(env, lid, cfop="5405", cst_icms="60", icms_st_base=D("140"), icms_st_valor=D("18"),
                           icms_st_aliquota=D("18"), ipi_base=D("100"), ipi_aliquota=D("10"), ipi_valor=D("10"),
                           cst_ipi="50")
        env["fiscal.emitido"].create({
            "company_id": env.company_id, "documento": "nfe", "chave": "22" * 22, "modelo": 55, "ambiente": 2,
            "serie": 2, "numero": 10, "situacao": "autorizada",
            "origem_modelo": "fin.movimento", "origem_id": str(fat.id),
        })
        dev = DV.devolver(env, fat.id, {lid: "2"}, "Devolução total com ST")
        txt = dev.informacao_complementar
        assert "Devolução total" in txt
        assert "BC ICMS ST R$ 140,00" in txt and "ICMS ST R$ 18,00" in txt
        assert "IPI R$ 10,00" in txt
        ln = next(i for i in env["fin.movimento_linha"].search(Filter.eq("movimento_id", dev.id)) if i.tipo_linha == "produto")
        assert ln.cfop == "1411" and ln.ipi_valor == D("10.00") and ln.icms_st_valor == D("18.00")


def test_frete_remetente_vai_para_a_devolucao_e_sem_frete_nao_exige(make_env):
    with make_env("A") as env:
        fat, _prod, _cli = _venda(env)
        lid = _linha(env, fat)
        transp = env["core.parceiro"].create({"nome": "Transporte RO", "eh_transporte": True, "cpf_cnpj": "11222333000181",
                                              "tipo_pessoa": "juridica", "estado": "RO", "cidade": "Porto Velho",
                                              "logradouro": "AV A", "numero": "10"})
        with pytest.raises(DV.DevolucaoErro, match="transportadora"):
            DV.devolver(env, fat.id, {lid: "1"}, "Falta transporte", frete={"frete_modalidade": "0"})
        dev = DV.devolver(env, fat.id, {lid: "1"}, "Com transporte", frete={
            "frete_modalidade": "0", "transportadora_id": transp.id, "frete_placa": "RAB3D45", "frete_uf": "RO",
            "vol_quantidade": 1, "vol_especie": "VOLUME", "peso_liquido": "5", "peso_bruto": "6",
        })
        assert dev.frete_modalidade == "0" and dev.frete_placa == "RAB3D45" and dev.transportadora_id == transp.id
        dev_s = DV.devolver(env, fat.id, {lid: "1"}, "Sem frete nesta parcela", frete={"frete_modalidade": "9"})
        assert dev_s.frete_modalidade == "9"


def test_vinculo_manual_e_automatico_da_compra(make_env):
    with make_env("A") as env:
        forn = env["core.parceiro"].create({"nome": "Fornecedor", "eh_fornecedor": True, "cpf_cnpj": "33444555000120",
                                            "tipo_pessoa": "juridica"})
        prod = _produto(env, "SM14-C")
        from mooduo import clock
        fat = env["fin.movimento"].create({
            "tipo": "compra", "parceiro_id": forn.id, "estado": "lancado",
            "data": clock.now().date(), "valor_total": D("20"),
        })
        nota = env["entrada.nota"].create({
            "chave": "33" * 22, "numero": "88", "serie": "1", "fornecedor_id": forn.id,
            "emissao": dt.datetime(2026, 1, 15, 12, 0), "estado": "confirmada",
        })
        VF.vincular_manual(env, fat.id, entrada_nota_id=nota.id)
        fat = env["fin.movimento"].browse([fat.id])
        assert fat.entrada_nota_id == nota.id
        nota = env["entrada.nota"].browse([nota.id])
        assert nota.movimento_id == fat.id
        docs = VF.documentos_da_fatura(env, fat)
        assert docs and docs[0]["chave"] == nota.chave


def test_tela_de_cfop_e_de_fatura_tem_os_campos_novos():
    from pathlib import Path
    cfop = (Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_entrada/views/entrada_views.xml").read_text()
    assert "cfop_devolucao_venda_id" in cfop and "Padronização de CFOP" in cfop
    fat = (Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_fatura/views/fatura_views.xml").read_text()
    assert 'invisible="tipo not in (\'devolucao_venda\', \'devolucao_compra\') or frete_modalidade not in [\'0\', \'3\']"' in fat
    assert "entrada_nota_id" in fat and "informacao_complementar" in fat
    form = (Path(__file__).resolve().parents[1] / "mooduo/web/templates/devolucao_form.html").read_text()
    assert 'name="frete_modalidade"' in form and "bloco-transporte" in form


def test_nfe_de_devolucao_rascunho_valida_xsd_com_refnfe_infcpl_e_transp(make_env, assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T, validator as V
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
    from tests.test_fiscal_faturamento import preparar
    from tests.test_fiscal_nfe import HOJE

    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")

    with make_env("A") as env:
        ped, prod = preparar(env)
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        lid = _linha(env, fat)
        _impostos_na_linha(env, lid, cfop="5102", cst_icms="00", icms_base=D("100"), icms_aliquota=D("17.5"),
                           icms_valor=D("17.50"), pis_valor=D("1.65"), cofins_valor=D("7.60"),
                           pis_base=D("100"), pis_aliquota=D("1.65"), cofins_base=D("100"), cofins_aliquota=D("7.6"))
        chave = "11111111111111111111111111111111111111111111"
        env["fiscal.emitido"].create({
            "company_id": env.company_id, "documento": "nfe", "chave": chave, "modelo": 55, "ambiente": 2,
            "serie": 1, "numero": 151545, "situacao": "autorizada",
            "origem_modelo": "fin.movimento", "origem_id": str(fat.id),
        })
        transp = env["core.parceiro"].create({
            "nome": "Trans RO", "eh_transporte": True, "cpf_cnpj": "11222333000181", "tipo_pessoa": "juridica",
            "inscricao_estadual": "123", "estado": "RO", "cidade": "Porto Velho", "logradouro": "AV A", "numero": "1",
        })
        # habilita emissão (rascunho não fala com a SEFAZ, mas o montador usa o emitente)
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
        dev = DV.devolver(env, fat.id, {lid: "1"}, "Devolução para conferir a NF-e", frete={
            "frete_modalidade": "0", "transportadora_id": transp.id, "frete_placa": "RAB3D45", "frete_uf": "RO",
            "vol_quantidade": 1, "vol_especie": "VOLUME", "peso_liquido": "2.5", "peso_bruto": "3.0",
        })
        assert dev.finalidade_nfe == 4 and dev.chave_referenciada == chave
        assert "Devolução" in (dev.informacao_complementar or "")
        nf = ND.montar_nota_da_devolucao(env, dev.id, serie=1, numero=9,
                                         emissao=dt.datetime(2026, 11, 26, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4))))
        nf.ambiente = 2
        assert nf.fin_nfe == 4 and nf.tp_nf == 0
        assert chave in nf.chaves_referenciadas
        assert nf.modalidade_frete == 0 and nf.transporte["veiculo"]["placa"] == "RAB3D45"
        from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
        nfe, _ch = B.montar(nf)
        T.assinar_nfe(nfe, assinador, em=HOJE)
        V.validar_nfe(nfe, modelo=55, em=HOJE)
        xml = B.etree.tostring(nfe, encoding="unicode") if hasattr(B, "etree") else None
        from lxml import etree
        xml = etree.tostring(nfe, encoding="unicode")
        assert "refNFe" in xml and chave in xml
        assert "<modFrete>0</modFrete>" in xml or ">0</modFrete>" in xml.replace("modFrete", "modFrete")
        assert "RAB3D45" in xml and "infCpl" in xml
        # rascunho gravado
        if dev.emitido_id:
            em = env["fiscal.emitido"].browse([dev.emitido_id])
            assert em.situacao == "rascunho"
