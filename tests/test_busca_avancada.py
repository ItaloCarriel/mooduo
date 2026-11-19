"""Busca das listas no padrão do Odoo: por campo, filtro personalizado, favoritos e a busca das janelas."""

from __future__ import annotations

from decimal import Decimal as D

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from mooduo.web.app import app

    return TestClient(app)


def _login(c: TestClient, user: str) -> None:
    from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD

    c.post("/logout")
    senha = ADMIN_PASSWORD if user == "admin" else DEMO_PASSWORD
    assert c.post("/login", data={"login": user, "senha": senha}).status_code == 200


def _produtos(env, prefixo="BUSCAV"):
    a = env["core.produto"].create({"sku": f"{prefixo}-A", "nome": "Azeite avançado", "gtin": "7891110000011", "uom": "un",
                                    "preco_base": D("25.00")})
    b = env["core.produto"].create({"sku": f"{prefixo}-B", "nome": "Café avançado", "uom": "kg", "preco_base": D("5.00")})
    return a, b


def test_filtro_personalizado_valida_cada_condicao_e_filtra(make_env):
    from mooduo.orm import registry
    from mooduo.web import busca_avancada as B

    with make_env("A") as env:
        a, b = _produtos(env)
        cls = registry.get("core.produto")

        def achar(*regras):
            conds = B.parse_c(list(regras), cls)
            ids = {r.id for r in env["core.produto"].search(B.dominio_condicoes(cls, conds), limit=500)}
            return a.id in ids, b.id in ids

        # o que é inválido (campo, operador ou valor) é descartado, nunca vira SQL
        conds = B.parse_c(["preco_base|maior|10", "nome|contem|Azeite", "preco_base|menor|abc", "inexistente|igual|1",
                           "nome|xx|1", "sem_barra", "uom|igual|nao_existe"], cls)
        assert [c["op"] for c in conds] == ["maior", "contem"]
        assert B.rotulo_condicao(conds[0]) == "Preço de varejo > 10"
        assert achar("preco_base|maior|10") == (True, False)
        assert achar("preco_base|menor_igual|5,00") == (False, True)                      # vírgula decimal
        assert achar("nome|contem|AVANÇADO") == (True, True)                               # sem diferenciar maiúsculas
        assert achar("nome|nao_contem|azeite", "sku|contem|BUSCAV") == (False, True)       # as regras são E
        assert achar("gtin|definido", "sku|contem|BUSCAV") == (True, False)
        assert achar("gtin|nao_definido", "sku|contem|BUSCAV") == (False, True)            # nulo conta como não definido
        assert achar("uom|igual|kg", "sku|contem|BUSCAV") == (False, True)
        assert achar("uom|diferente|kg", "sku|contem|BUSCAV") == (True, False)
        assert achar("ativo|verdadeiro", "sku|contem|BUSCAV") == (True, True)
        assert achar("local_created_at|maior_igual|2020-01-01", "sku|contem|BUSCAV") == (True, True)   # data contra data e hora
        assert achar("local_created_at|menor|2020-01-01", "sku|contem|BUSCAV") == (False, False)
        assert achar("local_created_at|maior_igual|01/01/2020", "sku|contem|BUSCAV") == (True, True)   # dd/mm/aaaa também vale


def test_busca_por_campo_e_campos_extras_da_lista(make_env):
    from mooduo import views as V
    from mooduo.orm import registry
    from mooduo.web import busca_avancada as B
    from mooduo.web.renderer import SearchSpec

    with make_env("A") as env:
        a, b = _produtos(env, "BUSCAV2")
        cls = registry.get("core.produto")
        raiz, _v, _e = V.resolve(env.conn, "core.produto", "search")
        spec = SearchSpec(raiz, cls)
        B.completar_campos(env, spec, "core.produto")
        nomes = [n for n, _l, _d in spec.campos]
        assert {"nome", "sku", "gtin"} <= set(nomes) and "sync_status" not in nomes       # sem campo técnico
        assert B.parse_s(["gtin:789", "nome:", "xx:1", "nome:azeite"], spec) == [("gtin", "789"), ("nome", "azeite")]
        # mesmo campo com dois textos: OU; campos diferentes: E
        dom = B.dominio_campos(spec, [("nome", "azeite"), ("nome", "café"), ("sku", "BUSCAV2")])
        achados = {r.id for r in env["core.produto"].search(dom, limit=100)}
        assert achados == {a.id, b.id}
        dom = B.dominio_campos(spec, [("nome", "azeite"), ("nome", "café"), ("gtin", "789111"), ("sku", "BUSCAV2")])
        assert {r.id for r in env["core.produto"].search(dom, limit=100)} == {a.id}


def test_listas_mostram_a_faceta_e_ignoram_parametro_invalido():
    with _client() as c:
        _login(c, "admin")
        h = c.get("/produtos?s=sku:zzz-nao-existe-9").text
        assert "Código (SKU): zzz-nao-existe-9" in h and "Nenhum produto encontrado" in h
        h = c.get("/produtos?c=preco_base|maior|999999999").text
        assert "Preço de varejo &gt; 999999999" in h and "Nenhum produto encontrado" in h
        assert c.get("/produtos?s=campo_falso:x&c=lixo&c=nome|xx|1").status_code == 200          # inválidos são ignorados
        h = c.get("/produtos").text
        assert 'data-campos="' in h and "data-filtro-abrir" in h and "Salvar busca atual" in h  # painel completo


def test_favoritos_salvar_listar_padrao_compartilhar_e_excluir():
    with _client() as c:
        _login(c, "admin")
        assert c.post("/busca/favoritos", json={"model": "core.produto", "nome": "", "consulta": "s=sku:x"}).status_code == 422
        assert c.post("/busca/favoritos", json={"model": "core.produto", "nome": "Vazio", "consulta": ""}).status_code == 422
        assert c.post("/busca/favoritos", json={"model": "nao.existe", "nome": "x", "consulta": "q=1"}).status_code == 422
        ok = c.post("/busca/favoritos", json={"model": "core.produto", "nome": "Meu teste", "padrao": True,
                                              "compartilhada": True, "consulta": "?s=sku:zzz&offset=40&lixo=1"})
        assert ok.status_code == 200
        fid = ok.json()["id"]
        itens = c.get("/busca/favoritos?model=core.produto").json()["itens"]
        meu = next(i for i in itens if i["id"] == fid)
        assert meu["consulta"] == "s=sku%3Azzz" and meu["padrao"] and meu["compartilhada"] and meu["meu"]   # só o que a lista entende
        # sem nenhum parâmetro, a lista abre na busca padrão
        r = c.get("/produtos", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/produtos?s=sku%3Azzz&pd=1"
        assert c.get("/produtos?view=list", follow_redirects=False).status_code == 200          # com parâmetro, não redireciona
        assert "Meu teste" in c.get("/produtos?view=list").text
        # outra pessoa vê a compartilhada, não a tem como padrão e não consegue excluir
        _login(c, "ana")
        visto = next(i for i in c.get("/busca/favoritos?model=core.produto").json()["itens"] if i["id"] == fid)
        assert visto["meu"] is False and visto["padrao"] is False
        assert c.post(f"/busca/favoritos/{fid}/excluir").status_code == 404
        _login(c, "admin")
        assert c.post(f"/busca/favoritos/{fid}/excluir").status_code == 200
        assert all(i["id"] != fid for i in c.get("/busca/favoritos?model=core.produto").json()["itens"])
        assert c.get("/produtos", follow_redirects=False).status_code == 200


def test_janela_de_busca_aceita_facetas_de_campo_e_busca_geral():
    with _client() as c:
        _login(c, "admin")
        d = c.get("/selecionar/core.produto?q=&s=gtin:zzz-nao-existe").json()
        assert d["total"] == 0 and {"nome", "sku", "gtin"} <= {x["n"] for x in d["campos"]}
        assert c.get("/selecionar/core.produto?q=&s=campo_falso:x").json()["total"] > 0              # campo desconhecido: ignora
        todos = c.get("/selecionar/core.produto?q=").json()["total"]
        assert c.get("/selecionar/core.produto?q=&g=zzz-nao-existe-9").json()["total"] == 0           # busca geral como faceta
        assert c.get("/selecionar/core.produto?q=&g=a&g=e").json()["total"] <= todos                  # facetas se somam (E)
        d = c.get("/api/relacao?model=core.produto&q=&s=sku:zzz-nao-existe").json()
        assert d["total"] == 0 and any(x["n"] == "sku" for x in d["campos"])
        assert c.get("/api/relacao?model=core.produto&q=&g=zzz-nao-existe-9").json()["total"] == 0


def test_boleto_fica_no_item_do_diario_e_nao_na_janela_de_pagamento():
    import uuid

    with _client() as c:
        _login(c, "admin")
        outro = uuid.uuid4()
        assert c.get(f"/financeiro/lancamentos/{outro}/boleto", follow_redirects=False).status_code == 303   # linha que não existe
        assert c.post(f"/financeiro/lancamentos/{outro}/boleto?modal=1", data={"boleto_codigo": "1"},
                      follow_redirects=False).status_code == 303


def test_grupo_personalizado_e_filtro_padrao_nas_listas():
    from mooduo.web.renderer import SearchSpec
    from xml.etree import ElementTree as ET
    from mooduo.orm import registry

    spec = SearchSpec(ET.fromstring('<search><field name="nome"/><filter name="a" string="A" domain="[]" default="1"/>'
                                    '<filter name="b" string="B" domain="[]"/></search>'), registry.get("core.produto"))
    assert spec.padroes == ["a"]
    with _client() as c:
        _login(c, "admin")
        h = c.get("/produtos?g=sku").text                                       # grupo personalizado: um campo qualquer
        assert "Adicionar grupo personalizado" in h and "o-facet-group" in h
        assert "o-facet-group" not in c.get("/produtos?g=campo_falso").text


def test_buscas_em_memoria_tem_filtro_e_grupo_personalizados():
    from mooduo.web.busca import Busca

    class Req:
        def __init__(self, qs):
            from starlette.datastructures import QueryParams
            self.query_params = QueryParams(qs)
            self.url = type("U", (), {"path": "/x", "query": qs})()

    linhas = [{"nome": "alfa", "qtd": 3, "ativo": True}, {"nome": "beta", "qtd": 9, "ativo": False}]
    b = Busca(Req("c=qtd|maior|5"), linhas, textos=lambda r: r["nome"])
    assert [r["nome"] for r in b.rows] == ["beta"] and b.facets and "Adicionar" not in b.filtro_dados and b.filtro_dados
    assert [r["nome"] for r in Busca(Req("c=nome|contem|AL"), linhas, textos=lambda r: r["nome"]).rows] == ["alfa"]
    g = Busca(Req("g=ativo"), linhas, textos=lambda r: r["nome"])
    assert [k for k, _ in g.groups] == ["Não", "Sim"]
    assert len(Busca(Req("c=qtd|maior|x"), linhas, textos=lambda r: r["nome"]).rows) == 2        # condição inválida: ignora
    d = Busca(Req(""), linhas, textos=lambda r: r["nome"], filtros=[("k", "G", "K", lambda r: r["qtd"] > 5)], padroes=["k"])
    assert [r["nome"] for r in d.rows] == ["beta"] and d.pd


def test_modulos_sincronizacao_e_logs_tem_filtro_personalizado():
    with _client() as c:
        _login(c, "admin")
        for url in ("/modulos", "/sincronizacao?ver=todos", "/configuracoes/tecnico/logs?situacao=todas"):
            assert "Adicionar filtro personalizado" in c.get(url).text, url
        h = c.get("/modulos?c=" + "nome|contem|zzz-nao-existe-9").text
        assert "contém zzz-nao-existe-9" in h
        assert c.get("/sincronizacao?ver=todos&c=empresa|contem|zzz-nao-existe-9").status_code == 200
        assert c.get("/sincronizacao?ver=todos&g=tipo").status_code == 200
        assert c.get("/configuracoes/tecnico/logs?situacao=todas&c=mensagem|contem|zzz").status_code == 200
