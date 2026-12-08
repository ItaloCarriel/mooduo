"""Definições do site: nome, endereço, domínio, visual, no ar, ícone da aba e imagem ao compartilhar."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

import base64

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    SiteErro, criar_site, definir_nome, publicar_site, remover_site, site_da_empresa,
)

# PNG 1×1 válido
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def test_nome_do_site(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        definir_nome(env, site, "  Loja Nova TESTE  ")
        assert site_da_empresa(env).nome == "Loja Nova TESTE"
        for ruim in ("", "   ", "x" * 121):
            with pytest.raises(SiteErro):
                definir_nome(env, site, ruim)


@pytest.fixture
def cliente(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        publicar_site(env)
        sub = site_da_empresa(env).subdominio
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c, sub
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


def test_tela_de_definicoes_e_volta(cliente, make_env):
    c, sub = cliente
    assert 'href="/site/definicoes"' in c.get("/site").text
    tela = c.get("/site/definicoes")
    assert tela.status_code == 200
    for texto in ("Nome do site", "No ar", "Endereço", "Subdomínio", "Domínio próprio", "Visual",
                  "Ícone da aba", "Imagem ao compartilhar"):
        assert texto in tela.text, texto
    assert 'name="volta" value="/site/definicoes"' in tela.text
    corpo = tela.text.split("Definições do site", 1)[1]
    for texto in ("Loja online", "Blog", "Fórum", "Cursos", "Idioma", "Karma"):
        assert texto not in corpo

    r = c.post("/site/definicoes/nome", data={"nome": "Nome Definições TESTE"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/site/definicoes"
    assert "Nome Definições TESTE" in c.get(f"/s/{sub}/").text

    r = c.post("/site/no-ar", data={"ligado": "0", "volta": "/site/definicoes"}, follow_redirects=False)
    assert r.headers["location"] == "/site/definicoes"
    assert c.get(f"/s/{sub}/").status_code == 404
    r = c.post("/site/no-ar", data={"ligado": "1", "volta": "https://outro.invalid/"}, follow_redirects=False)
    assert r.headers["location"] == "/site"                    # só volta para telas do site
    assert c.get(f"/s/{sub}/").status_code == 200

    r = c.post("/site/dominio", data={"subdominio": sub, "dominio": "", "volta": "/site/definicoes"},
               follow_redirects=False)
    assert r.headers["location"] == "/site/definicoes"
    r = c.post("/site/tema", data={"paleta": "empresa", "fonte": "Inter", "raio": "8px", "volta": "/site/definicoes"},
               follow_redirects=False)
    assert r.headers["location"] == "/site/definicoes"
    r = c.post("/site/tema", data={"paleta": "empresa", "fonte": "Inter", "raio": "8px"}, follow_redirects=False)
    assert r.headers["location"] == "/site"


def test_favicon_e_imagem_ao_compartilhar(cliente, make_env):
    c, sub = cliente
    r = c.post("/site/definicoes/imagem", data={"campo": "favicon"},
               files={"arquivo": ("icone.png", PNG, "image/png")}, follow_redirects=False)
    assert r.status_code == 303
    r = c.post("/site/definicoes/imagem", data={"campo": "imagem_social"},
               files={"arquivo": ("social.png", PNG, "image/png")}, follow_redirects=False)
    with make_env("A") as env:
        site = site_da_empresa(env)
        fav, social = site.favicon_midia_id, site.imagem_social_midia_id
    assert fav and social
    html = c.get(f"/s/{sub}/").text
    assert f'<link rel="icon" href="/s/{sub}/midia/{fav}">' in html
    assert f'<meta property="og:image" content="https://{sub}.sites.mooduo.app/midia/{social}">' in html
    assert c.get(f"/s/{sub}/midia/{fav}").status_code == 200
    assert f"/site/midia/{fav}" in c.get("/site/definicoes").text

    c.post("/site/definicoes/imagem", data={"campo": "favicon", "remover": "1"})
    c.post("/site/definicoes/imagem", data={"campo": "nao-existe"},
           files={"arquivo": ("x.png", PNG, "image/png")})
    with make_env("A") as env:
        assert not site_da_empresa(env).favicon_midia_id
    assert 'rel="icon"' not in c.get(f"/s/{sub}/").text
