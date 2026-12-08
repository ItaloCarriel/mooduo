"""Editor de menu do site: item interno e externo, dois níveis com setas, "Mostrar no menu" e o cabeçalho público."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    SiteErro, adicionar_item_menu, atualizar_item_menu, atualizar_pagina, criar_pagina, criar_site,
    excluir_item_menu, itens_do_editor, menu_ativo, mover_item_menu, publicar_site, remover_site, site_da_empresa,
)
from mooduo.orm import Filter


def _item(env, rotulo):
    return env["site.menu"].search(Filter.eq("rotulo", rotulo), limit=1)


def _topo(env, site):
    return [i.rotulo for i, nivel in itens_do_editor(env, site) if nivel == 0]


def test_item_externo_e_interno_e_url_invalida(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        ext = adicionar_item_menu(env, "Loja online", tipo="externo", url="https://exemplo.invalid/loja")
        assert ext.url == "https://exemplo.invalid/loja" and ext.ativo and not ext.parent_id
        contato = env["site.pagina"].search(
            Filter.and_(Filter.eq("site_id", site.id), Filter.eq("eh_inicio", False)), limit=1)
        interno = adicionar_item_menu(env, "Fale conosco", tipo="pagina", pagina_id=contato.id)
        assert interno.url == contato.caminho and not interno.pagina_id
        for ruim in ("javascript:alert(1)", "data:text/html,oi", "ftp://x", ""):
            with pytest.raises(SiteErro):
                adicionar_item_menu(env, "Ruim", tipo="externo", url=ruim)
        with pytest.raises(SiteErro):
            adicionar_item_menu(env, "Sem página", tipo="pagina", pagina_id=None)
        with pytest.raises(SiteErro):
            adicionar_item_menu(env, "  ", tipo="externo", url="https://exemplo.invalid")
        assert {"Loja online", "Fale conosco"} <= set(_topo(env, site))


def test_arvore_de_dois_niveis_com_setas(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        a = adicionar_item_menu(env, "AAA", url="https://exemplo.invalid/a")
        b = adicionar_item_menu(env, "BBB", url="https://exemplo.invalid/b")
        c = adicionar_item_menu(env, "CCC", url="https://exemplo.invalid/c")
        mover_item_menu(env, b.id, "dentro")                       # BBB vira submenu de AAA
        assert env["site.menu"].browse([b.id]).parent_id == a.id
        with pytest.raises(SiteErro):
            mover_item_menu(env, b.id, "dentro")                   # já é submenu: só dois níveis
        mover_item_menu(env, c.id, "dentro")                       # CCC entra no item de cima (AAA)
        assert env["site.menu"].browse([c.id]).parent_id == a.id
        with pytest.raises(SiteErro):                              # AAA tem itens dentro: não vira submenu
            mover_item_menu(env, a.id, "dentro")
        mover_item_menu(env, c.id, "subir")                        # CCC antes de BBB no submenu
        filhos = [i.rotulo for i, nivel in itens_do_editor(env, site) if nivel == 1 and i.parent_id == a.id]
        assert filhos == ["CCC", "BBB"]
        mover_item_menu(env, c.id, "fora")                         # volta ao primeiro nível, logo depois de AAA
        topo = _topo(env, site)
        assert topo.index("CCC") == topo.index("AAA") + 1
        assert not env["site.menu"].browse([c.id]).parent_id
        antes = _topo(env, site).index("CCC")
        mover_item_menu(env, c.id, "descer")
        assert _topo(env, site).index("CCC") == min(antes + 1, len(_topo(env, site)) - 1)
        with pytest.raises(SiteErro):
            mover_item_menu(env, c.id, "fora")


def test_mostrar_no_menu_do_item_de_pagina_e_o_esta_no_menu_da_pagina(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        pagina = criar_pagina(env, "Promo Menu TESTE")
        item = env["site.menu"].search(Filter.eq("pagina_id", pagina.id), limit=1)
        atualizar_item_menu(env, item.id, rotulo="Promoções", ativo=False)
        assert env["site.pagina"].browse([pagina.id]).no_menu is False
        assert item.id not in {i.id for i in menu_ativo(env, site)}
        # o nome escolhido no editor fica quando a página é salva de novo
        atualizar_pagina(env, env["site.pagina"].browse([pagina.id]), titulo_seo="x", no_menu=True)
        item = env["site.menu"].browse([item.id])
        assert item.rotulo == "Promoções" and item.ativo
        with pytest.raises(SiteErro):
            excluir_item_menu(env, item.id)                        # item de página: só "Mostrar no menu"
        ext = adicionar_item_menu(env, "Externo", url="https://exemplo.invalid")
        excluir_item_menu(env, ext.id)
        assert not env["site.menu"].browse([ext.id])


def test_rotulo_que_era_o_nome_da_pagina_acompanha_a_troca(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        pagina = criar_pagina(env, "Nome Velho")
        item = env["site.menu"].search(Filter.eq("pagina_id", pagina.id), limit=1)
        mover_item_menu(env, item.id, "subir")                     # mexeu no editor: personalizado
        assert env["site.menu"].browse([item.id]).personalizado
        atualizar_pagina(env, env["site.pagina"].browse([pagina.id]), nome="Nome Novo")
        assert env["site.menu"].browse([item.id]).rotulo == "Nome Novo"
        assert site


@pytest.fixture
def site_a(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        publicar_site(env)
        rascunho = criar_pagina(env, "Rascunho Menu TESTE")          # nunca publicada
        adicionar_item_menu(env, "Loja externa TESTE", url="https://exemplo.invalid/loja")
        sub = site_da_empresa(env).subdominio
        dados = {"sub": sub, "rascunho": rascunho.id}
    yield dados
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


def test_cabecalho_publico_com_externo_e_sem_pagina_nao_publicada(site_a, make_env):
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        html = c.get(f"/s/{site_a['sub']}/").text
        assert 'href="https://exemplo.invalid/loja"' in html and "Loja externa TESTE" in html
        assert "Rascunho Menu TESTE" not in html
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        tela = c.get("/site/menu")
        assert tela.status_code == 200 and "Loja externa TESTE" in tela.text and "Não publicada" in tela.text
        r = c.post("/site/menu", data={"rotulo": "Blog externo TESTE", "tipo": "externo",
                                       "url": "https://exemplo.invalid/blog"}, follow_redirects=False)
        assert r.status_code == 303
        r = c.post("/site/menu", data={"rotulo": "Ruim TESTE", "tipo": "externo", "url": "javascript:alert(1)"})
        assert r.status_code == 200
        with make_env("A") as env:
            assert _item(env, "Blog externo TESTE")
            assert not _item(env, "Ruim TESTE")
            item = _item(env, "Loja externa TESTE")
        c.post(f"/site/menu/{item.id}", data={"rotulo": "Loja externa TESTE", "url": "https://exemplo.invalid/loja"})
        with make_env("A") as env:
            assert _item(env, "Loja externa TESTE").ativo is False        # sem "ativo": sai do menu
        assert "Loja externa TESTE" not in c.get(f"/s/{site_a['sub']}/").text
