"""Sincronização sai da home e vira o submenu "Sincronização" de Configurações, entre Balanças e Técnico. A pílula do
cabeçalho continua sendo a entrada do dia a dia, para qualquer pessoa."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

TODOS = {"mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_estoque", "mooduo_catalogo"}


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def test_sincronizacao_entra_em_configuracoes_antes_do_tecnico():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for(TODOS))
    assert "sincronizacao" not in [a["key"] for a in novos]
    conf = next(a for a in novos if a["key"] == "configuracoes")
    rotulos = [m[0] for m in conf["menus"]]
    assert rotulos.index("Balanças") + 1 == rotulos.index("Sincronização") == rotulos.index("Técnico") - 1
    assert dict(conf["menus"])["Sincronização"] == [("Aguardando envio", "/sincronizacao?ver=pendentes"),
                                                     ("Histórico", "/sincronizacao?ver=todos")]
    assert A.current_app("/sincronizacao", novos)["key"] == "configuracoes"


def test_estoque_continua_antes_das_tabelas_do_catalogo():
    A = _web()
    catalogo = next(a for a in A._apps_dentro_de_outro(A.apps_for(TODOS)) if a["key"] == "catalogo")
    rotulos = [m[0] for m in catalogo["menus"]]
    assert rotulos.index("Cadastrar vários") + 1 == rotulos.index("Estoque") == rotulos.index("Tabelas") - 1


def _menu(html):
    nav = re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)
    return nav


@pytest.mark.parametrize("login", ["admin", "ana"])
def test_tela_abre_em_configuracoes_para_qualquer_um(login):
    senha = ADMIN_PASSWORD if login == "admin" else DEMO_PASSWORD
    with TestClient(_web().app) as c:
        assert c.post("/login", data={"login": login, "senha": senha}).status_code == 200
        home = c.get("/").text
        assert 'data-app="sincronizacao"' not in home
        assert 'href="/sincronizacao"' in home                         # a pílula do cabeçalho continua
        for url in ("/sincronizacao", "/sincronizacao?ver=todos"):
            r = c.get(url)
            assert r.status_code == 200, url
            assert re.search(r'class="o-menu-brand"[^>]*>Configurações<', r.text), url
            nav = _menu(r.text)
            assert "/sincronizacao?ver=pendentes" in nav and "/sincronizacao?ver=todos" in nav
        nav = _menu(c.get("/sincronizacao?ver=todos").text)
        assert re.search(r'o-menu-drop active"[^>]*>\s*<summary>Sincronização', nav)
