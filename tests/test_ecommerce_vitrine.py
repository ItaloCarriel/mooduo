"""Vitrine com filtros reais e favoritos: usa somente cadastros sintéticos."""
from __future__ import annotations

import re
import uuid
from urllib.parse import parse_qs, urlsplit
from html import unescape

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa


def test_vitrine_marcas_busca_paginacao_favoritos_e_checkout(make_env, request):
    from mooduo.web.app import app

    etiqueta = uuid.uuid4().hex[:10]
    sites_novos = []
    por_empresa = {}

    def limpar():
        for sigla, conjunto in por_empresa.items():
            with make_env(sigla, rollback=False) as env:
                if sigla in sites_novos:
                    remover_site(env)
                env.conn.execute("DELETE FROM ecommerce_publicacao WHERE company_id=%s AND produto_id=ANY(%s)",
                                 (env.company_id, conjunto["produtos"]))
                env.conn.execute("DELETE FROM core_produto WHERE company_id=%s AND id=ANY(%s)",
                                 (env.company_id, conjunto["produtos"]))
                env.conn.execute("DELETE FROM ecommerce_categoria WHERE company_id=%s AND id=ANY(%s)",
                                 (env.company_id, conjunto["categorias"]))
                env.conn.execute("DELETE FROM catalogo_marca WHERE company_id=%s AND id=ANY(%s)",
                                 (env.company_id, conjunto["marcas"]))

    request.addfinalizer(limpar)

    def preparar(sigla, qtd):
        with make_env(sigla, rollback=False) as env:
            site = site_da_empresa(env)
            if not site:
                site = criar_site(env)
                sites_novos.append(sigla)
            publicar_site(env)
            trilha = por_empresa[sigla] = {"produtos": [], "categorias": [], "marcas": []}
            marca = env["catalogo.marca"].create({"company_id":env.company_id,"nome":f"Marca {sigla}-{etiqueta}"}).id
            trilha["marcas"].append(marca)
            nome_cat = "Categoria " + etiqueta
            S.criar_categoria(env,site,nome_cat)
            categoria = next(c["id"] for c in S.categorias(env,site) if c["nome"] == nome_cat)
            trilha["categorias"].append(categoria)
            for i in range(qtd + 1):
                p = env["core.produto"].create({"company_id":env.company_id,"sku":f"{etiqueta}-{sigla}-{i:02d}",
                      "nome":f"Produto {etiqueta} {sigla} {i:02d}","preco_base":90,"marca_id":marca})
                trilha["produtos"].append(p.id)
                S.publicar_produto(env,site,p.id,ativo=i<qtd,categoria=categoria,descricao="")
            return f"/s/{site.subdominio}{S.LOJA}", marca, categoria, trilha["produtos"][:]

    loja, marca, cat, itens = preparar("A",25)
    _outra, marca_b, _cat_b, _itens_b = preparar("B",3)
    navegador = TestClient(app)
    base = {"q":etiqueta,"categoria":str(cat),"marca":str(marca)}
    r = navegador.get(loja,params=base)
    assert r.status_code == 200, r.text[-2400:]
    assert f'name="marca" value="{marca}" form="catalogo-filtros" checked' in r.text
    assert '<small title="25 produtos">25</small>' in r.text
    assert r.text.count('class="shop-catalogo__card vitrine__card"') == 24
    assert str(marca_b) not in r.text and f"Produto {etiqueta} B" not in r.text
    proxima = unescape(re.search(r'rel="next" href="([^"]+)"',r.text).group(1))
    assert parse_qs(urlsplit(proxima).query) == {**{k:[v] for k,v in base.items()},"p":["1"]}
    assert navegador.get(proxima).text.count('class="shop-catalogo__card vitrine__card"') == 1
    assert f"Produto {etiqueta} A 25" not in navegador.get(proxima).text
    assert "Nenhum produto encontrado" in navegador.get(loja,params={**base,"marca":str(marca_b)}).text
    r = navegador.get(loja,params={"q":f"{etiqueta}-A-03"})
    assert f"Cód: {etiqueta}-A-03" in r.text and f"Produto {etiqueta} A 04" not in r.text

    token = re.search(r'name="loja_token" value="([^"]+)"',r.text).group(1)
    favorito = navegador.post(loja+"/acao",data={**base,"acao":"favorito","produto":str(itens[3]),
                  "loja_token":token,"voltar_catalogo":"1"},follow_redirects=False)
    assert favorito.status_code == 303
    assert parse_qs(urlsplit(favorito.headers["Location"]).query) == {k:[v] for k,v in base.items()}
    r = navegador.get(loja,params={"favoritos":"1"})
    assert r.text.count('class="shop-catalogo__card vitrine__card"') == 1
    assert 'aria-pressed="true"' in r.text
    ficha = navegador.get(f"{loja}/produto/{itens[3]}")
    token = re.search(r'name="loja_token" value="([^"]+)"',ficha.text).group(1)
    compra = navegador.post(loja+"/acao",data={"acao":"comprar","produto":str(itens[3]),
                              "loja_token":token,"quantidade":"1"},follow_redirects=False)
    assert compra.status_code == 303 and compra.headers["Location"] == loja+"/conta"
    assert f"Produto {etiqueta} A 03" in navegador.get(loja+"/carrinho").text
