"""Redirecionamentos do Site: lista padrão, criação à mão, tipo 301/302 por registro; o automático continua 302."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    SiteErro, atualizar_pagina, atualizar_redirecionamento, criar_pagina, criar_redirecionamento, criar_site,
    excluir_redirecionamento, publicar_site, remover_site, resolver_publico, site_da_empresa,
)
from mooduo.orm import Filter


def test_manual_guarda_o_tipo_e_o_automatico_continua_302(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        publicar_site(env)
        site = site_da_empresa(env)
        r = criar_redirecionamento(env, "/promo-velha/", "/contato?x=1", "301")
        assert (r.caminho_antigo, r.caminho_novo, r.tipo, r.manual, r.ativo) == ("/promo-velha", "/contato", "301", True, True)
        assert resolver_publico(env, site, "/promo-velha")["tipo"] == 301
        t = criar_redirecionamento(env, "/natal", "https://exemplo.invalid/natal", "302")
        assert resolver_publico(env, site, "/natal") == {
            "pagina": None, "versao": None, "redireciona": "https://exemplo.invalid/natal", "tipo": 302}
        # automático: a página muda de endereço e o antigo leva ao novo com 302, como antes
        pagina = criar_pagina(env, "Ofertas Redir TESTE")
        antigo = pagina.caminho
        atualizar_pagina(env, env["site.pagina"].browse([pagina.id]), slug="ofertas-novas-teste")
        auto = env["site.redirecionamento"].search(Filter.eq("caminho_antigo", antigo), limit=1)
        assert auto and auto.tipo == "302" and auto.manual is False and auto.pagina_id == pagina.id
        assert resolver_publico(env, site, antigo)["tipo"] == 302
        # desligado: não redireciona mais
        atualizar_redirecionamento(env, r.id, "/promo-velha", "/contato", "301", False)
        assert resolver_publico(env, site, "/promo-velha") is None
        excluir_redirecionamento(env, t.id)
        assert not env["site.redirecionamento"].browse([t.id])


def test_validacoes_e_laco(make_env):
    with make_env("A") as env:
        criar_site(env)
        pagina = env["site.pagina"].search(Filter.eq("eh_inicio", False), limit=1)
        a = criar_redirecionamento(env, "/a-teste", "/b-teste", "301")
        for origem, destino, tipo in [
            ("/b-teste", "/a-teste", "301"),            # laço A -> B -> A
            ("/x-teste", "/x-teste", "301"),            # para ele mesmo
            ("/a-teste", "/c-teste", "301"),            # já existe
            ("/", "/c-teste", "301"),                   # página inicial
            (pagina.caminho, "/c-teste", "301"),        # já é endereço de página
            ("sem-barra", "/c-teste", "301"),
            ("/c-teste", "javascript:alert(1)", "301"),
            ("/c-teste", "//outro.invalid", "301"),
            ("/c-teste", "/d-teste", "303"),
        ]:
            with pytest.raises((SiteErro, ValueError)):
                criar_redirecionamento(env, origem, destino, tipo)
        b = criar_redirecionamento(env, "/b-teste", "/c-teste", "302")
        with pytest.raises(SiteErro):                     # C -> A fecharia A -> B -> C -> A
            criar_redirecionamento(env, "/c-teste", "/a-teste", "301")
        atualizar_redirecionamento(env, b.id, "/b-teste", "/c-teste", "302", False)
        assert criar_redirecionamento(env, "/c-teste", "/a-teste", "301")   # B desligado: não há laço
        assert a


def test_outra_empresa_nao_mexe(make_env):
    with make_env("A") as env:
        criar_site(env)
        rid = criar_redirecionamento(env, "/so-a-teste", "/contato", "301").id
        with pytest.raises(SiteErro):
            excluir_redirecionamento(env, None)
    with make_env("B") as env:
        with pytest.raises(SiteErro):
            atualizar_redirecionamento(env, rid, "/so-a-teste", "/x", "301", True)


@pytest.fixture
def site_a(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        publicar_site(env)
        criar_redirecionamento(env, "/velha-teste", "/", "301")
        dados = {"sub": site_da_empresa(env).subdominio}
    yield dados
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


def test_lista_tela_e_resposta_publica(site_a, make_env):
    from mooduo.web.app import app

    sub = site_a["sub"]
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get(f"/s/{sub}/velha-teste", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == f"/s/{sub}/"
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert "/site/redirecionamentos" in c.get("/site").text
        lista = c.get("/site/redirecionamentos")
        assert lista.status_code == 200 and "/velha-teste" in lista.text
        assert c.get("/site/redirecionamentos/novo").status_code == 200
        r = c.post("/site/redirecionamentos/novo",
                   data={"origem": "/temp-teste", "destino": "/", "tipo": "302"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/site/redirecionamentos/")
        rid = r.headers["location"].rsplit("/", 1)[1]
        assert c.get(f"/s/{sub}/temp-teste", follow_redirects=False).status_code == 302
        tela = c.get(f"/site/redirecionamentos/{rid}")
        assert tela.status_code == 200 and "/temp-teste" in tela.text and "Temporário (302)" in tela.text
        c.post(f"/site/redirecionamentos/{rid}",
               data={"origem": "/temp-teste", "destino": "/", "tipo": "301", "ativo": "1"})
        assert c.get(f"/s/{sub}/temp-teste", follow_redirects=False).status_code == 301
        so_temp = c.get("/site/redirecionamentos", params={"f": "temporarios"}).text
        assert "/temp-teste" not in so_temp
        # a lista genérica não cria nem arquiva por fora do serviço
        assert c.post("/site/redirecionamentos/arquivar", data={"ids": rid}, follow_redirects=False).status_code in (303, 404, 405)
        c.post(f"/site/redirecionamentos/{rid}/excluir")
        with make_env("A") as env:
            assert not env["site.redirecionamento"].search(Filter.eq("caminho_antigo", "/temp-teste"), limit=1)
        assert c.get(f"/s/{sub}/temp-teste", follow_redirects=False).status_code == 404
