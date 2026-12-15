"""Site › Páginas com a barra padrão das listas: filtros, agrupar, favorito, só leitura e "Está no menu"."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    atualizar_pagina, criar_pagina, criar_site, menu_ativo, publicar_site, remover_site, site_da_empresa,
)
from mooduo.orm import Filter

BASE = "/site/conteudo/paginas"


@pytest.fixture
def site_a(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        fora = criar_pagina(env, "Fora Lista TESTE")
        atualizar_pagina(env, fora, no_menu=False, titulo_seo="Fora", descricao_seo="Página fora do menu")
        publicar_site(env)
        site = site_da_empresa(env)
        dados = {"sub": site.subdominio, "fora": fora.id, "caminho_fora": env["site.pagina"].browse([fora.id]).caminho}
    yield dados
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        env.conn.execute("DELETE FROM settings_busca_favorita WHERE model = 'site.pagina'")
        remover_site(env)


@pytest.fixture
def cliente(site_a):
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


def test_no_menu_padrao_ligado_e_desligar_tira_do_menu(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        pagina = criar_pagina(env, "Promo TESTE")
        assert pagina.no_menu is True
        itens = {i.pagina_id for i in menu_ativo(env, site)}
        assert pagina.id in itens
        atualizar_pagina(env, pagina, no_menu=False)
        assert pagina.id not in {i.pagina_id for i in menu_ativo(env, site)}
        atualizar_pagina(env, pagina, no_menu=True)
        assert pagina.id in {i.pagina_id for i in menu_ativo(env, site)}


def test_pagina_fora_do_menu_continua_no_ar_mas_sai_do_menu_publico(cliente, site_a):
    pagina = cliente.get(f"/s/{site_a['sub']}{site_a['caminho_fora']}")
    assert pagina.status_code == 200
    inicio = cliente.get(f"/s/{site_a['sub']}/")
    assert inicio.status_code == 200
    assert f'href="/s/{site_a["sub"]}{site_a["caminho_fora"]}"' not in inicio.text
    assert "Fora Lista TESTE" not in inicio.text


def test_sites_abrem_no_kanban_nativo_com_busca_e_filtros(cliente, make_env):
    base = "/site/sites"
    with make_env("A") as env:
        site = site_da_empresa(env)
        site_id, nome, sub, token = site.id, site.nome, site.subdominio, site.dominio_token

    # Primeira entrada em Kanban; o cartão abre o gestor (a ficha), não a página pública.
    tela = cliente.get(base)
    assert tela.status_code == 200
    assert 'class="o-kanban-record' in tela.text and f'href="{base}/{site_id}"' in tela.text
    assert "Gerenciar site" in tela.text and nome in tela.text and sub in tela.text
    assert token and token not in tela.text
    assert f'{base}/exportar' not in tela.text
    abertura = cliente.get(f"{base}/{site_id}", follow_redirects=False)
    assert abertura.status_code == 303 and abertura.headers["location"] == "/site"
    assert cliente.get(f"{base}/00000000-0000-0000-0000-000000000001").status_code == 404

    lista = cliente.get(base, params={"view": "list", "q": sub, "f": "no_ar"})
    assert lista.status_code == 200 and 'class="o-list' in lista.text
    assert f'href="{base}/{site_id}"' in lista.text
    filtrada = cliente.get(base, params={"view": "kanban", "f": "fora_do_ar"})
    assert filtrada.status_code == 200 and f'{base}/{site_id}' not in filtrada.text


def test_paginas_abrem_no_kanban_e_cartao_leva_ao_editor(cliente, site_a):
    tela = cliente.get(BASE)
    assert tela.status_code == 200 and 'class="o-kanban-record' in tela.text
    assert f'href="{BASE}/{site_a["fora"]}"' in tela.text
    assert "Fora Lista TESTE" in tela.text


def test_lista_de_paginas_com_barra_filtros_e_agrupar(cliente, site_a):
    r = cliente.get(BASE + "?view=list")
    assert r.status_code == 200
    h = r.text
    for coluna in ("Título da página", "URL da página", "Está indexado", "Está no menu", "Otimizado", "Está publicado"):
        assert coluna in h
    assert "Fora Lista TESTE" in h and "Contato" in h
    assert 'data-campos="' in h or "busca_campos" in h or "Buscar" in h          # barra padrão
    # filtro "Fora do menu": só a página desligada
    r = cliente.get(BASE + "?view=list&f=fora_do_menu")
    assert "Fora Lista TESTE" in r.text and ">Contato<" not in r.text
    # filtro "No menu" + texto
    r = cliente.get(BASE + "?view=list&f=no_menu&q=Fora Lista")
    assert "Fora Lista TESTE" not in r.text.split("o-content", 1)[-1]
    # "Otimizadas" x "Sem SEO"
    r = cliente.get(BASE + "?view=list&f=otimizadas")
    assert "Fora Lista TESTE" in r.text
    r = cliente.get(BASE + "?view=list&f=sem_seo")
    assert "Fora Lista TESTE" not in r.text.split("o-content", 1)[-1]
    # publicadas: todas foram publicadas
    r = cliente.get(BASE + "?view=list&f=nao_publicadas")
    assert "Fora Lista TESTE" not in r.text.split("o-content", 1)[-1]
    # agrupar por página pai
    r = cliente.get(BASE + "?view=list&g=parent_id")
    assert r.status_code == 200 and "Fora Lista TESTE" in r.text


def test_favorito_padrao_da_lista_de_paginas(cliente, site_a):
    ok = cliente.post("/busca/favoritos", json={"model": "site.pagina", "nome": "Fora do menu", "padrao": True,
                                                "consulta": "f=fora_do_menu"})
    assert ok.status_code == 200, ok.text
    r = cliente.get(BASE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(BASE + "?f=fora_do_menu")
    assert "Fora do menu" in cliente.get(BASE + "?view=list").text


def test_lista_generica_nao_grava_e_abrir_vai_para_o_editor(cliente, site_a, make_env):
    fora = site_a["fora"]
    r = cliente.get(f"{BASE}/{fora}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/site/paginas/{fora}"
    r = cliente.get(f"{BASE}/novo", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/site#nova-pagina"
    # gravar pela lista genérica não existe: caminho, menu e redirecionamento só pelo editor
    assert cliente.post(BASE, data={"nome": "Burla", "caminho": "/burla"}, follow_redirects=False).status_code in (303, 405)
    assert cliente.post(f"{BASE}/{fora}", data={"caminho": "/burla"}, follow_redirects=False).status_code in (303, 405)
    assert cliente.post(f"{BASE}/{fora}/arquivar", follow_redirects=False).status_code in (303, 404, 405)
    assert cliente.get(f"{BASE}/importar", follow_redirects=False).status_code in (303, 404, 405, 422)
    assert cliente.get("/x/site.pagina", follow_redirects=False).status_code == 303
    with make_env("A") as env:
        pagina = env["site.pagina"].browse([fora])
        assert pagina.caminho == site_a["caminho_fora"] and pagina.ativo
        assert not env["site.pagina"].search(Filter.eq("nome", "Burla"), limit=1)


def test_bloqueio_so_deixa_ler_e_exportar():
    from starlette.requests import Request

    from mooduo.web.app import app  # noqa: F401  (carrega as rotas sob demanda, entre elas as listas do site)
    from mooduo.web.records import CONFIG

    bloqueio = CONFIG["site.pagina"]["bloqueio"]

    def req(metodo, caminho):
        return Request({"type": "http", "method": metodo, "path": caminho, "query_string": b"", "headers": []})

    assert bloqueio(req("GET", BASE), {}) is None
    assert bloqueio(req("POST", BASE + "/exportar"), {}) is None
    for metodo, caminho in (("POST", BASE), ("GET", BASE + "/novo"), ("POST", BASE + "/arquivar"),
                            ("GET", BASE + "/importar"), ("POST", BASE + "/importar")):
        r = bloqueio(req(metodo, caminho), {})
        assert r is not None and r.status_code == 303


def test_editor_grava_esta_no_menu_e_dentro_de_vira_busca(cliente, site_a, make_env):
    fora = site_a["fora"]
    tela = cliente.get(f"/site/paginas/{fora}")
    assert tela.status_code == 200
    assert 'data-model="site.pagina"' in tela.text and 'name="no_menu"' in tela.text
    assert '<select id="pagina-pai"' not in tela.text
    inicio = cliente.get("/site")
    assert 'data-model="site.pagina"' in inicio.text and '<select id="parent_id"' not in inicio.text
    assert 'href="/site/conteudo/paginas"' in inicio.text
    with make_env("A") as env:
        pagina = env["site.pagina"].browse([fora])
        dados = {"nome": pagina.nome, "slug": pagina.slug, "parent_id": str(pagina.parent_id), "ordem": "10",
                 "titulo_seo": "Fora", "descricao_seo": "Página fora do menu", "palavras_chave": "",
                 "indexar": "1", "no_menu_campo": "1", "no_menu": "1"}
    r = cliente.post(f"/site/paginas/{fora}", data=dados, follow_redirects=False)
    assert r.status_code == 303
    with make_env("A") as env:
        assert env["site.pagina"].browse([fora]).no_menu is True
        site = site_da_empresa(env)
        assert fora in {i.pagina_id for i in menu_ativo(env, site)}
