"""SEO técnico do site: sitemap.xml, robots.txt, canonical e og:image. Só páginas publicadas e indexadas."""
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    atualizar_pagina, criar_pagina, criar_site, definir_no_ar, publicar_site, remover_site,
    site_da_empresa,
)


@pytest.fixture
def site_a(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        oculta = criar_pagina(env, "Oculta SEO TESTE")
        atualizar_pagina(env, oculta, indexar=False)
        rascunho = criar_pagina(env, "Rascunho SEO TESTE")
        publicar_site(env)
        # o rascunho perde a publicação: volta a ser só rascunho
        env.conn.execute("UPDATE site_pagina SET publicado_versao_id = NULL WHERE id = %s", (rascunho.id,))
        site = site_da_empresa(env)
        dados = {"sub": site.subdominio, "oculta": env["site.pagina"].browse([oculta.id]).caminho,
                 "rascunho": env["site.pagina"].browse([rascunho.id]).caminho}
    yield dados
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


def test_sitemap_robots_e_canonical(site_a, make_env):
    from mooduo.web.app import app

    sub = site_a["sub"]
    origem = f"https://{sub}.sites.mooduo.app"
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get(f"/s/{sub}/sitemap.xml")
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
        assert f"<loc>{origem}/</loc>" in r.text
        assert site_a["oculta"] not in r.text and site_a["rascunho"] not in r.text
        assert "<lastmod>" in r.text
        robots = c.get(f"/s/{sub}/robots.txt")
        assert robots.status_code == 200 and f"Sitemap: {origem}/sitemap.xml" in robots.text
        assert "Disallow: /" not in robots.text
        inicio = c.get(f"/s/{sub}/").text
        assert f'<link rel="canonical" href="{origem}/">' in inicio
        assert f'<meta property="og:url" content="{origem}/">' in inicio
        oculta = c.get(f"/s/{sub}{site_a['oculta']}").text
        assert f'href="{origem}{site_a["oculta"]}"' in oculta and 'content="noindex"' in oculta
        # na raiz do subdomínio também (o host vira /s/{chave})
        h = {"host": f"{sub}.sites.mooduo.app"}
        assert c.get("/sitemap.xml", headers=h).status_code == 200
        assert "Sitemap:" in c.get("/robots.txt", headers=h).text
        assert c.get("/s/nao-existe-teste/sitemap.xml").status_code == 404

        with make_env("A", rollback=False) as env:
            definir_no_ar(env, site_da_empresa(env), False)
        try:
            assert c.get(f"/s/{sub}/sitemap.xml").status_code == 404
            fora = c.get(f"/s/{sub}/robots.txt").text
            assert "Disallow: /" in fora and "Sitemap:" not in fora
        finally:
            with make_env("A", rollback=False) as env:
                definir_no_ar(env, site_da_empresa(env), True)


def test_og_image_da_primeira_imagem_e_origem_do_dominio_verificado():
    from mooduo.web.app import app  # noqa: F401  (carrega o app antes do módulo do site)
    from mooduo.web.site_web import _primeira_midia, origem_publica

    arvore = [{"tipo": "secao", "props": {}, "filhos": [
        {"tipo": "texto", "props": {"texto": "oi"}},
        {"tipo": "galeria", "props": {"itens": [{"midia_id": "m-galeria"}]}}]},
        {"tipo": "imagem", "props": {"midia_id": "m-depois"}}]
    assert _primeira_midia(arvore) == "m-galeria"
    assert _primeira_midia([], [{"props": {"midia_id": ""}}]) is None

    class S:
        subdominio = "loja"
        dominio_personalizado = "Loja.com.br"
        dominio_status = "verificado"
    assert origem_publica(S) == "https://loja.com.br"
    S.dominio_status = "pendente"
    assert origem_publica(S) == "https://loja.sites.mooduo.app"
