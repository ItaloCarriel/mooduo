"""País, estado e cidade: o Brasil e os municípios do IBGE, com o estado preso ao país."""

from decimal import Decimal

import pytest

from mooduo.orm import Filter


def test_brasil_traz_estados_e_cidades(make_env):
    from mooduo.addons.mooduo_clientes.localidades import _dados, aplicar

    dados = _dados()
    with make_env("A") as env:
        assert aplicar(env) == 0
        pais = env["clientes.pais"].search(Filter.eq("codigo", "BR"))
        assert len(pais) == 1
        assert pais.nome == "Brasil" and pais.codigo_telefone == 55 and pais.codigo_ibge == "1058"
        assert pais.company_id is None
        ro = env["clientes.estado"].search(
            Filter.and_(Filter.eq("codigo", "RO"), Filter.eq("pais_id", pais.id)))
        assert ro.nome == "Rondônia" and ro.codigo_ibge == "11" and ro.pais_id == pais.id
        pv = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"))
        assert pv.nome == "Porto Velho" and pv.estado_id == ro.id and pv.pais_id == pais.id
        assert pv.company_id is None
        assert env["clientes.estado"].search_count(Filter.eq("pais_id", pais.id)) == len(dados["estados"])
        assert env["clientes.cidade"].search_count(Filter.eq("pais_id", pais.id)) == len(dados["cidades"])

        with pytest.raises(ValueError, match="país"):
            env["clientes.estado"].create({"nome": "Sem país", "codigo": "ZZ"})

        outro = env["clientes.pais"].create({"nome": "Argentina", "codigo": "ar"})
        assert outro.codigo == "AR" and outro.company_id is None
        with pytest.raises(ValueError, match="não pertence"):
            env["clientes.cidade"].create({
                "nome": "Cidade teste", "codigo_ibge": "9999999",
                "pais_id": outro.id, "estado_id": ro.id,
            })
        criada = env["clientes.cidade"].create({
            "nome": "Cidade teste", "codigo_ibge": "9999999", "estado_id": ro.id,
        })
        assert criada.pais_id == pais.id and criada.estado_id == ro.id

        ro.write({"aliquota_interestadual": "7", "aliquota_interna": "17,5"})
        ro = env["clientes.estado"].browse([ro.id])
        assert ro.aliquota_interestadual == Decimal("7.00")
        assert ro.aliquota_interna == Decimal("17.50")
        with pytest.raises(ValueError, match="0 a 100"):
            ro.write({"aliquota_interna": "120"})


def test_cidade_do_cadastro_segue_o_estado(make_env):
    import xml.etree.ElementTree as ET

    from mooduo.addons.mooduo_clientes.localidades import ligar_cadastros
    from mooduo.web.renderer import FormHelper

    with make_env("A") as env:
        pv = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"))
        manaus = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1302603"))
        cls = type(env["core.parceiro"])

        def lista(uf, enviado=None):
            ajuda = FormHelper(env, cls, ET.fromstring("<form/>"), row={"estado": uf},
                               submitted=enviado, names={}, active_company="")
            return ajuda.cidades("estado")

        de_ro = lista("RO")
        assert pv.id in {i for i, _n, _b in de_ro}
        assert manaus.id not in {i for i, _n, _b in de_ro}
        assert len(lista("MG")) > 300
        assert lista("") == []
        de_am = lista("RO", {"estado": "AM"})
        assert manaus.id in {i for i, _n, _b in de_am} and pv.id not in {i for i, _n, _b in de_am}

        certo = env["core.parceiro"].create({"nome": "Certo", "estado": "RO", "cidade_id": pv.id})
        assert certo.cidade == "Porto Velho" and certo.estado == "RO"
        herda = env["core.parceiro"].create({"nome": "Herda", "cidade_id": pv.id})
        assert herda.estado == "RO" and herda.cidade == "Porto Velho"
        with pytest.raises(ValueError, match="estado selecionado"):
            env["core.parceiro"].create({"nome": "Errado", "estado": "AM", "cidade_id": pv.id})

        antigo = env["core.parceiro"].create({"nome": "Antigo", "cidade": "São Paulo", "estado": "SP"})
        assert antigo.cidade_id is None
        ligar_cadastros(env)
        antigo = env["core.parceiro"].browse([antigo.id])
        paulo = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "3550308"))
        assert antigo.cidade_id == paulo.id

        empresa = env["core.company"].browse([env.company_id])
        empresa.write({"uf": "RO", "cidade_id": pv.id})
        empresa = env["core.company"].browse([env.company_id])
        assert empresa.municipio == "Porto Velho" and empresa.uf == "RO"
        assert empresa.municipio_ibge == "1100205"


def test_busca_de_relacao_vale_para_qualquer_cadastro(make_env):
    """O mesmo formato serve cidade, classe, produto e o restante: não é só etiqueta."""
    import xml.etree.ElementTree as ET

    from mooduo.web.app import templates
    from mooduo.web.records import buscar_relacao, criar_relacao, meta_relacao
    from mooduo.web.renderer import FormHelper

    with make_env("A") as env:
        ro = buscar_relacao(env, "clientes.cidade", q="Porto Velho", uf="RO", limit=8)
        assert any(i["label"] == "Porto Velho" and i.get("ibge") == "1100205" for i in ro["itens"])
        assert buscar_relacao(env, "clientes.cidade", q="Manaus", uf="RO")["total"] == 0
        assert buscar_relacao(env, "clientes.cidade", q="a", uf="")["total"] == 0
        mg = buscar_relacao(env, "clientes.cidade", uf="MG", limit=5)
        assert mg["total"] > 300 and len(mg["itens"]) == 5
        assert meta_relacao("clientes.cidade")["criar"] is False
        assert meta_relacao("clientes.cidade")["novo"].endswith("/clientes/cidades/novo")
        assert meta_relacao("clientes.classe")["criar"] is True
        assert meta_relacao("clientes.pais")["criar"] is False
        assert meta_relacao("core.produto")["criar"] is False
        assert meta_relacao("core.produto")["novo"].endswith("/novo")
        feita = criar_relacao(env, "clientes.classe", "Balcão teste")
        assert feita["label"] == "Balcão teste"
        with pytest.raises(ValueError):
            criar_relacao(env, "clientes.cidade", "Cidade solta")

        cls = type(env["core.parceiro"])
        ajuda = FormHelper(env, cls, ET.fromstring("<form/>"), row={}, submitted=None, names={}, active_company="")
        caixa = templates.env.get_template("_arch.html").make_module()
        html = str(caixa.rel_box(ajuda, "many2one", "clientes.classe", "core.parceiro", "classe_cliente_id",
                                 "classe_cliente_id", [], False, "", "f-classe", "", "Classe de cliente"))
        assert 'data-rel="many2one"' in html and 'data-create="1"' in html
        assert 'data-model="clientes.classe"' in html
        cidade = str(caixa.rel_box(ajuda, "many2one", "clientes.cidade", "core.parceiro", "cidade_id",
                                   "cidade_id", [], True, "estado", "f-cidade", "", "Cidade"))
        assert 'data-uf-field="estado"' in cidade and "data-create" not in cidade
        etiquetas = str(caixa.rel_box(ajuda, "many2many", "clientes.classe", "core.parceiro", "x",
                                      "x", [("1", "Fornecedor")], False, "", "f-x", "", "Marcadores"))
        assert 'data-rel="many2many"' in etiquetas and "Fornecedor" in etiquetas and "o-rel-tag" in etiquetas
