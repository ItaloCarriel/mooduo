"""Ficha padrão de Produtos: a visibilidade e a gravação seguem os módulos da empresa."""
import uuid
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_core import segmentos
from mooduo.web import visibilidade_produto as vis


def _campos(raiz):
    return {campo.get("name") for campo in raiz.iter("field")}


def test_ficha_condiciona_apenas_campos_de_modulos_e_preserva_xml_tecnico(conn, monkeypatch):
    raiz, *_ = V.resolve(conn, "core.produto", "form")
    assert {"mao_de_obra", "controla_lote", "preco_caixa", "situacao_abc", "farmaco"} <= _campos(raiz)
    monkeypatch.setattr(vis, "instalados", lambda _conn: {"mooduo_catalogo", "mooduo_fiscal_br",
                                                        "mooduo_service", "mooduo_petshop", "mooduo_loja_roupas"})
    monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: {"mooduo_petshop", "mooduo_loja_roupas"})
    vis.adequar(SimpleNamespace(conn=conn, company_id=uuid.uuid4()), raiz)
    assert {"nome", "sku", "preco_base", "ncm_id", "mao_de_obra", "nao_desconta_ordem_servico"} <= _campos(raiz)
    assert not (_campos(raiz) & {"estoque_atual", "qtd_comprada", "controla_lote", "preco_caixa",
                                 "especies_pagamento_ids", "situacao_abc", "farmaco"})
    assert raiz.find(".//page[@name='estoque']") is None
    assert raiz.find(".//group[@name='op_venda']") is None


def test_produto_na_ficha_ignora_post_de_opcao_oculta_sem_apagar_valor(make_env, monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    com = {}
    with make_env("A", rollback=False) as env:
        p = env["core.produto"].create({"nome": "Ficha recortada teste", "sku": "TEST-" + uuid.uuid4().hex[:12],
                                      "preco_base": Decimal("25"), "preco_caixa": Decimal("22"),
                                      "nao_desconta_ordem_servico": True})
        com.update(pid=p.id, cid=env.company_id, sku=p.sku)
    real = segmentos.desligados

    def apenas_esta_empresa(conn, company_id):
        return real(conn, company_id) | ({"mooduo_service", "mooduo_petshop"} if company_id == com["cid"] else set())

    monkeypatch.setattr(segmentos, "desligados", apenas_esta_empresa)
    try:
        rota = f"/produtos/{com['pid']}"
        c = TestClient(W.app)
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        c.post("/empresa", data={"company_id": str(com["cid"]), "next": rota})
        r = c.get(rota)
        assert r.status_code == 200 and "Ficha recortada teste" in r.text
        assert 'name="preco_caixa"' not in r.text and 'name="nao_desconta_ordem_servico"' not in r.text
        resp = c.post(rota, data={"nome": "Nome atualizado teste", "sku": com["sku"], "preco_caixa": "99.90",
                                 "nao_desconta_ordem_servico": "0"}, follow_redirects=False)
        assert resp.status_code == 303
        with make_env("A") as env:
            p = env["core.produto"].browse([com["pid"]])
            assert p.nome == "Nome atualizado teste"
            assert p.preco_caixa == Decimal("22.00") and p.nao_desconta_ordem_servico
    finally:
        with make_env("A", rollback=False) as env:
            env["core.produto"].browse([com["pid"]]).write({"ativo": False})

def test_compartilhamento_e_rotulo_do_caixa_respeitam_contexto(conn, monkeypatch):
    env = SimpleNamespace(conn=conn, company_id=uuid.uuid4())
    monkeypatch.setattr(vis, "instalados", lambda _conn: {"mooduo_catalogo", "mooduo_pos_retail"})
    empresas = [env.company_id, uuid.uuid4()]
    casos = [(False, empresas, False), (True, empresas[:1], False), (True, empresas, True)]
    for admin, ids, mostrar in casos:
        raiz, *_ = V.resolve(conn, "core.produto", "form")
        ctx = {"user": {"is_admin": admin}, "all_company_ids": ids}
        monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: {"mooduo_pos_retail"} if not mostrar else set())
        vis.adequar(env, raiz, ctx)
        assert ("shared" in _campos(raiz)) == mostrar
        ativo = raiz.find(".//field[@name='ativo']")
        assert ativo.get("string") == ("Ativo (aparece no caixa)" if mostrar else "Ativo")


def test_aba_ecommerce_usa_a_publicacao_da_empresa_ativa(make_env, monkeypatch):
    import pytest

    # A ficha também funciona na instalação sem o pacote de loja.
    loja = pytest.importorskip("mooduo.addons.mooduo_ecommerce.servico")
    from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa

    with make_env("A") as env:
        p = env["core.produto"].create({"nome": "Produto da loja", "sku": uuid.uuid4().hex, "preco_base": Decimal("25")})
        site = site_da_empresa(env) or criar_site(env)
        ctx = {"user": {"is_admin": True}}
        monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: set())
        assert loja.instalada(env)
        loja.publicar_produto(env, site, p.id, ativo=True, categoria=None, descricao="Descrição real da loja")
        config = vis.loja_do_produto(env, ctx, p)
        assert config["url"] == f"/site/ecommerce/produtos/{p.id}" and config["marcado"]
        assert config["descricao"] == "Descrição real da loja"
        assert vis.loja_do_produto(env, {"user": {"is_admin": False}}, p) is None
        monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: {"mooduo_website"})
        assert vis.loja_do_produto(env, ctx, p) is None


def test_ficha_mostra_aba_e_abre_editor_do_produto(monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    item = {"url": "/site/ecommerce/produtos/123", "url_salvar": "/produtos/123/publicacao-loja",
            "categorias": [{"id": "abc", "nome": "Categoria de teste"}], "categoria_id": "abc",
            "descricao": "Descrição preparada", "publicado": True, "marcado": True, "com_foto": True}

    def estado_sintetico(_env, _ctx, rec):
        return item if not rec else None

    monkeypatch.setattr(vis, "loja_do_produto", estado_sintetico)
    c = TestClient(W.app)
    c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = c.get("/produtos/novo")
    assert r.status_code == 200
    assert 'data-tab-page="ecommerce"' in r.text and "Categoria de teste" in r.text
    assert 'href="/site/ecommerce/produtos/123"' in r.text
    assert '<option value="abc" selected>Categoria de teste</option>' in r.text
    for campo in ("publicado", "categoria", "descricao"):
        assert f'name="{campo}"' in r.text
    assert 'name="descricao" rows="2" maxlength="2000" form="produto-publicacao-inline" data-produto-loja-descricao>Descrição preparada' in r.text
    principal, separado = r.text.split('<form id="record-form"', 1)[1].split("</form>", 1)
    assert '<form' not in principal
    assert 'id="produto-publicacao-inline" method="post" action="/produtos/123/publicacao-loja"' in separado


def test_salvar_aba_ecommerce_respeita_empresa_e_modulo(make_env, monkeypatch):
    from contextlib import nullcontext

    import pytest
    from fastapi import HTTPException

    loja = pytest.importorskip("mooduo.addons.mooduo_ecommerce.servico")
    from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa
    from mooduo.web import records

    ctx = {"user": {"is_admin": True}}
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        p = env["core.produto"].create({"nome": "Testa publicar na loja", "sku": uuid.uuid4().hex,
                                      "preco_base": Decimal("25")})
        loja.criar_categoria(env, site, "Categoria da ficha")
        cat = next(c["id"] for c in loja.categorias(env, site) if c["nome"] == "Categoria da ficha")
        monkeypatch.setattr(records, "env_of", lambda _ctx: nullcontext(env))
        monkeypatch.setattr(records, "load_context", lambda _req: ctx)
        avisos = []
        monkeypatch.setattr(records, "toast", lambda _req, tipo, msg: avisos.append((tipo, msg)))
        monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: set())
        r = records.salvar_publicacao_do_produto(None, p.id, publicado=True, categoria=str(cat),
                                                 descricao="Descrição que vai ao site")
        assert r.status_code == 303 and r.headers["location"] == f"/produtos/{p.id}?tab=ecommerce"
        assert avisos[-1][0] == "success"
        publicada = loja.catalogo(env, site, produtos=[p.id])[0]
        assert publicada["publicado"] and publicada["categoria_id"] == cat
        assert publicada["descricao"] == "Descrição que vai ao site"
        records.salvar_publicacao_do_produto(None, p.id, publicado=False, categoria="", descricao="")
        assert not loja.catalogo(env, site, produtos=[p.id])[0]["publicado"]

        with pytest.raises(HTTPException) as ausente:
            records.salvar_publicacao_do_produto(None, uuid.uuid4(), False, "", "")
        assert ausente.value.status_code == 404
        ctx["user"]["is_admin"] = False
        with pytest.raises(HTTPException) as sem_permissao:
            records.salvar_publicacao_do_produto(None, p.id, True, "", "")
        assert sem_permissao.value.status_code == 403
        ctx["user"]["is_admin"] = True
        monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: {"mooduo_website"})
        with pytest.raises(HTTPException) as desligada:
            records.salvar_publicacao_do_produto(None, p.id, True, "", "")
        assert desligada.value.status_code == 404
