"""Fiscal: do pedido de venda à NF-e — dados do cadastro, cálculo de IBS/CBS (alíquota do estado e do município de
destino, reduções do produto), obrigatoriedade pela matriz de versões, vínculo com o pedido e emissão com a SEFAZ
simulada. Empresa A é ajustada para Porto Velho/RO, regime normal (CRT 3), dentro da transação do teste."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.orm import Filter

from .test_fiscal_nfe import HOJE, assinador, lote, resposta_soap, sefaz  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


def preparar(env, *, ibs=True, cbs=True, cst_ibs="000", crt_normal=True):
    """Empresa A em Porto Velho/RO, regime normal; estado e cidade com IBS; produto e pedido de venda."""
    env.conn.execute("UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho', "
                     "regime_tributario=%s, inscricao_estadual='00000000000000', cnpj='12345678000195', logradouro='RUA TESTE', "
                     "numero='100', bairro='CENTRO', cep='76800000' WHERE id=%s",
                     ("normal" if crt_normal else "simples", env.company_id))
    if ibs:
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=0.1 WHERE codigo='RO'")
        env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=0 WHERE codigo_ibge='1100205'")
    fiscal = {"ibs_cbs_cst": cst_ibs, "ibs_cbs_classe_tributaria": "000001" if cst_ibs else None,
              "cbs_percentual": D("0.9") if cbs else None}
    ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "84713012"), limit=1)
    if ncm:
        ncm.write(fiscal)                                   # IBS/CBS do produto vêm do NCM (campos do produto são derivados)
    else:
        ncm = env["fiscal.ncm"].create({"codigo": "84713012", "descricao": "Maquina de processamento de dados", **fiscal})
    prod = env["core.produto"].create({
        "sku": "FISC-1", "nome": "Notebook", "uom": "un", "ncm_id": ncm.id, "origem_mercadoria": "0",
        "cfop_saida": "5102", "icms_cst_csosn": "00", "icms_aliquota": D("17.5"), "pis_cst_saida": "01",
        "pis_percentual_saida": D("1.65"), "cofins_cst_saida": "01", "cofins_percentual_saida": D("7.6")})
    cli = env["core.parceiro"].create({
        "nome": "Cliente SA", "cpf_cnpj": "98765432000110", "tipo_pessoa": "juridica", "inscricao_estadual": "123456",
        "estado": "RO", "municipio_ibge": "1100205", "logradouro": "RUA B", "numero": "5", "bairro": "CENTRO",
        "cidade": "Porto Velho", "cep": "76800000"})
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Notebook", "quantidade": D("2"), "preco_unitario": D("50")})]})
    return ped, prod


def test_nota_montada_do_cadastro_com_ibs_cbs(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env)
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4))))
        assert nf.emitente.crt == 3 and nf.emitente.endereco.uf == "RO" and nf.destinatario.ind_ie == 1
        it = nf.itens[0]
        assert (it.ncm, it.cfop, it.icms["valor"]) == ("84713012", "5102", D("17.50"))
        assert it.ibscbs["ibs_uf"]["v"] == D("0.10") and it.ibscbs["cbs"]["v"] == D("0.90")   # 100 * 0,1% e 100 * 0,9%
        assert nf.cod_municipio_ibs == "1100205" and nf.pagamentos[0].valor == D("100.00") and nf.numero == 1


def test_reducao_do_produto_vira_gred(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["fiscal.ncm"].search(Filter.eq("codigo", "84713012"), limit=1).write({"cbs_reducao_percentual": D("60")})
        it = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc)).itens[0]
        assert it.ibscbs["cbs"]["v"] == D("0.36") and it.ibscbs["cbs"]["red"]["p_efet"] == D("0.3600")
        assert it.ibscbs["ibs_uf"]["v"] == D("0.10")             # a redução é só da CBS


def test_ibscbs_obrigatorio_bloqueia_item_sem_dados(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env, cst_ibs=None, cbs=False)
        with pytest.raises(FT.DadoFiscalAusente, match="IBS/CBS"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))


def test_estado_sem_aliquota_de_ibs_bloqueia(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env, ibs=False)
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=NULL WHERE codigo='RO'")
        with pytest.raises(FT.DadoFiscalAusente, match="alíquota do IBS estadual"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))


def test_antes_da_vigencia_nao_gera_ibscbs(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env, cst_ibs=None, cbs=False)
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 7, 1, 10, tzinfo=dt.timezone.utc))
        assert nf.itens[0].ibscbs is None and nf.cod_municipio_ibs == ""          # PL_009g: sem os grupos novos


def test_simples_nao_gera_grupo_ibscbs_do_regime_normal(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env, crt_normal=False)
        env["core.produto"].browse([prod.id]).write({"icms_cst_csosn": "102"})
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
        assert nf.emitente.crt == 1 and nf.itens[0].ibscbs is None


def test_produto_sem_ncm_ou_cst_icms_explica_onde_corrigir(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"icms_cst_csosn": None})
        with pytest.raises(FT.DadoFiscalAusente, match="Tributação de Saída.*CST/CSOSN do ICMS"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
        env["core.produto"].browse([prod.id]).write({"icms_cst_csosn": "10"})
        with pytest.raises(NotImplementedError, match="CST/CSOSN 10"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))


def test_numeracao_sequencial_por_serie(make_env):
    with make_env("A") as env:
        assert FT.proximo_numero(env, "nfe", 1) == 1
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "9" * 44, "ambiente": 2, "serie": 1, "numero": 7,
                                      "situacao": "autorizada"})
        assert FT.proximo_numero(env, "nfe", 1) == 8 and FT.proximo_numero(env, "nfe", 2) == 1


def test_emite_a_venda_ligada_ao_pedido_e_nao_duplica(make_env, monkeypatch, assinador):
    soap_falso, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, soap_falso.sessao, 2, None))
    with make_env("A") as env:
        ped, _ = preparar(env)
        with pytest.raises(FS.EmissaoNaoHabilitada):
            FT.emitir_venda(env, ped.id, em=HOJE)                      # empresa não habilitada: nada acontece
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe = true WHERE id=%s", (env.company_id,))
        r = FT.emitir_venda(env, ped.id, em=HOJE)
        assert r.situacao == "autorizada" and chamadas == ["autorizacao"]
        linha = dict(env["fiscal.emitido"].search(Filter.eq("origem_id", str(ped.id)), limit=1)._records[0])
        assert linha["origem_modelo"] == "venda.pedido" and linha["situacao"] == "autorizada" and linha["numero"] == 1
        assert etree.fromstring(linha["xml_autorizado"].encode()) is not None
        from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

        with pytest.raises(ErroFiscal, match="Já existe a NF-e"):
            FT.emitir_venda(env, ped.id, em=HOJE)                      # o mesmo pedido não vira duas notas
        assert chamadas == ["autorizacao"]


def test_cadastro_da_empresa_incompleto_e_explicado(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env)
        env.conn.execute("UPDATE core_company SET logradouro=NULL, cep=NULL WHERE id=%s", (env.company_id,))
        with pytest.raises(FT.DadoFiscalAusente, match="falta Endereço, CEP"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))


# --------------------------------------------------------------------------- NF-e a partir da FATURA de cliente
def _fatura(env):
    from mooduo.addons.mooduo_fatura import servico as F

    ped, prod = preparar(env)
    ped = F.confirmar_venda(env, ped)
    return ped, F.faturar_venda(env, ped)


def test_nota_montada_da_fatura_igual_a_do_pedido(make_env):
    with make_env("A") as env:
        ped, fat = _fatura(env)
        emissao = dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
        da_fatura = FT.montar_nota_da_fatura(env, fat.id, emissao=emissao, numero=1)
        do_pedido = FT.montar_nota_da_venda(env, ped.id, emissao=emissao, numero=1)
        assert da_fatura.itens[0].ibscbs["cbs"]["v"] == do_pedido.itens[0].ibscbs["cbs"]["v"] == D("0.90")
        assert da_fatura.pagamentos[0].valor == D("100.00") and da_fatura.destinatario.documento == "98765432000110"
        with pytest.raises(FT.DadoFiscalAusente, match="fatura de cliente"):
            FT.montar_nota_da_fatura(env, ped.id)                      # um pedido não é fatura


def _rotulos(rec):
    import mooduo.web.app  # noqa: F401  (carrega o app antes: fatura_web importa o router)
    from mooduo.web.fatura_web import botoes_movimento

    return {b["label"]: b for b in botoes_movimento(rec)}


def test_botao_emitir_nfe_fica_na_fatura_so_se_habilitada(make_env):
    with make_env("A") as env:
        ped, fat = _fatura(env)
        assert "Emitir NF-e" not in _rotulos(fat)                                # empresa não habilitada
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe = true WHERE id=%s", (env.company_id,))
        b = _rotulos(env["fin.movimento"].browse([fat.id]))["Emitir NF-e"]
        assert b["url"] == f"/financeiro/movimentos/{fat.id}/emitir-nfe" and "HOMOLOGAÇÃO" in b["confirm"]
        assert "Emitir NF-e" not in {x["label"] for x in __import__("mooduo.web.fatura_web", fromlist=["x"]).botoes_venda(ped)}
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "8" * 44, "ambiente": 2, "situacao": "autorizada",
                                      "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        r = _rotulos(env["fin.movimento"].browse([fat.id]))
        assert "Emitir NF-e" not in r and r["Ver NF-e"]["method"] == "get" and "8" * 44 in r["Ver NF-e"]["url"]


def test_emite_a_fatura_ligada_a_ela_e_nao_duplica(make_env, monkeypatch, assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    soap_falso, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, soap_falso.sessao, 2, None))
    with make_env("A") as env:
        ped, fat = _fatura(env)
        with pytest.raises(FS.EmissaoNaoHabilitada):
            FT.emitir_fatura(env, fat.id, em=HOJE)
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe = true WHERE id=%s", (env.company_id,))
        r = FT.emitir_fatura(env, fat.id, em=HOJE)
        assert r.situacao == "autorizada" and chamadas == ["autorizacao"]
        linha = dict(env["fiscal.emitido"].search(Filter.eq("origem_id", str(fat.id)), limit=1)._records[0])
        assert linha["origem_modelo"] == "fin.movimento" and linha["numero"] == 1 and linha["pacote_xsd"] == "PL_010h"
        with pytest.raises(ErroFiscal, match="Já existe a NF-e"):
            FT.emitir_fatura(env, fat.id, em=HOJE)
        assert chamadas == ["autorizacao"]


def test_rota_emitir_nfe_responde_erro_amigavel_para_fatura_inexistente():
    import uuid

    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": "19980618"})
        r = c.post(f"/financeiro/movimentos/{uuid.uuid4()}/emitir-nfe", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/financeiro/movimentos/")


def test_lista_de_uma_vez_tudo_o_que_falta_nos_produtos(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"cfop_saida": None, "icms_cst_csosn": None, "pis_cst_saida": None})
        with pytest.raises(FT.DadoFiscalAusente) as e:
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
        m = str(e.value)
        assert "Notebook" in m and "CFOP de saída" in m and "CST/CSOSN do ICMS" in m and "CST do PIS" in m


def test_municipio_do_cliente_vem_da_relacao_cidade_e_endereco_e_obrigatorio(make_env):
    with make_env("A") as env:
        ped, _ = preparar(env)
        cli = env["core.parceiro"].browse([ped.parceiro_id])
        cid = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"), limit=1)
        cli.write({"municipio_ibge": None, "cidade_id": cid.id})                   # como no cadastro real: só a relação
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
        assert nf.destinatario.endereco.cod_municipio == "1100205" and nf.cod_municipio_ibs == "1100205"
        cli.write({"cidade_id": None, "cidade": "Porto Velho"})                        # sem relação: acha pelo nome + UF
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
        assert nf.destinatario.endereco.cod_municipio == "1100205"
        cli.write({"logradouro": None, "cep": None})
        with pytest.raises(FT.DadoFiscalAusente, match="falta Endereço, CEP"):
            FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc))
