"""Personalizar menus enxerga o menu fundido: Estoque dentro do Catálogo, Notas recebidas e Entrada de mercadoria
dentro de Compras e Sincronização dentro de Configurações são editáveis como parte do app dono; a migração 0009 leva
as regras antigas para o dono e apaga as órfãs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

MIGRACAO = (Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_settings" / "migrations"
            / "0009_menu_do_usuario_fusao.sql")


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c
        for k in ("catalogo", "compras", "configuracoes"):
            c.post("/conta/menus/restaurar", data={"app": k})


def _campos(html):
    return re.findall(r'name="k-(\d+)" value="([^"]+)"', html)


def _apps_da_pagina(html):
    return re.findall(r'href="/conta/menus\?app=([a-z_]+)"', html)


def _menu(html):
    nav = re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)
    return re.findall(r'<a [^>]*href="([^"]+)"', nav)


def _salvar_escondendo(web, app_key, esconder):
    h = web.get(f"/conta/menus?app={app_key}").text
    dados = {"app": app_key}
    for n, chave in _campos(h):
        dados.update({"k-" + n: chave, "p-" + n: n, "r-" + n: ""})
        if chave != esconder:
            dados["v-" + n] = "1"
    return web.post("/conta/menus", data=dados, follow_redirects=False)


@pytest.mark.parametrize(("antigo", "dono"), [("estoque", "catalogo"), ("dfe", "compras"), ("entrada", "compras"),
                                              ("sincronizacao", "configuracoes")])
def test_app_de_dentro_nao_e_editavel_sozinho_e_leva_ao_dono(web, antigo, dono):
    r = web.get(f"/conta/menus?app={antigo}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/conta/menus?app={dono}"
    apps = _apps_da_pagina(web.get(f"/conta/menus?app={dono}").text)
    assert dono in apps and antigo not in apps


def test_compras_lista_notas_e_entrada_com_os_filhos(web):
    h = web.get("/conta/menus?app=compras").text
    chaves = [c for _n, c in _campos(h)]
    for chave in ("grupo:Notas recebidas", "/dfe?aba=nfe", "grupo:Entrada de mercadoria", "/entrada",
                  "/entrada/parcelas/lista"):
        assert chave in chaves, chave
    assert chaves.index("grupo:Notas recebidas") < chaves.index("/dfe?aba=nfe")


def test_esconder_um_filho_persiste_e_restaurar_volta_ao_padrao(web):
    assert _salvar_escondendo(web, "compras", "/entrada/parcelas/lista").status_code == 303
    assert "/entrada/parcelas/lista" not in _menu(web.get("/compras").text)
    assert "/entrada/parcelas/lista" not in _menu(web.get("/entrada").text)       # mesma regra na tela da Entrada
    assert "/entrada/parcelas/lista" in [c for _n, c in _campos(web.get("/conta/menus?app=compras").text)]  # dá para voltar
    web.post("/conta/menus/restaurar", data={"app": "compras"})
    assert "/entrada/parcelas/lista" in _menu(web.get("/compras").text)


def test_esconder_movimentos_do_estoque_no_catalogo(web):
    """O defeito antigo: quem tentava esconder Movimentos (Estoque) não conseguia."""
    assert _salvar_escondendo(web, "catalogo", "/estoque/movimentos").status_code == 303
    assert "/estoque/movimentos" not in _menu(web.get("/produtos").text)
    web.post("/conta/menus/restaurar", data={"app": "catalogo"})
    assert "/estoque/movimentos" in _menu(web.get("/produtos").text)


def test_restaurar_pela_chave_antiga_volta_o_dono(web):
    assert _salvar_escondendo(web, "catalogo", "/estoque/movimentos").status_code == 303
    web.post("/conta/menus/restaurar", data={"app": "estoque"})
    assert "/estoque/movimentos" in _menu(web.get("/produtos").text)


def _admin(conn):
    return conn.execute("SELECT id FROM core_user WHERE login = 'admin'").fetchone()[0]


def test_migracao_leva_as_regras_para_o_dono_e_apaga_as_orfas(conn):
    uid = _admin(conn)
    with conn.transaction():
        conn.execute("DELETE FROM settings_menu_usuario WHERE user_id = %s", (uid,))
        for app_key, chave, rotulo, pos, oculto in [
                ("entrada", "/entrada/parcelas/lista", None, 2, True),      # escondido: passa
                ("entrada", "/entrada", "Notas", 0, False),                 # renomeado: passa
                ("entrada", "/entrada/conferencias/lista", None, 1, False),  # sem efeito: não passa
                ("entrada", "grupo:Tabelas", None, 3, True),                # submenu do app de dentro: não passa
                ("estoque", "/estoque/movimentos", None, 1, True),
                ("sincronizacao", "/sincronizacao?ver=todos", "Tudo", 1, False),
                ("dfe", "/dfe?aba=erros", None, 3, True),
                ("compras", "/dfe?aba=erros", None, 9, False)]:             # regra do dono já existe: fica a dela
            conn.execute("INSERT INTO settings_menu_usuario (user_id, app_key, chave, rotulo, posicao, oculto) "
                         "VALUES (%s,%s,%s,%s,%s,%s)", (uid, app_key, chave, rotulo, pos, oculto))
    try:
        with conn.transaction():
            conn.execute(MIGRACAO.read_text(encoding="utf-8"))
        linhas = {(a, c): (r, p, o) for a, c, r, p, o in conn.execute(
            "SELECT app_key, chave, rotulo, posicao, oculto FROM settings_menu_usuario WHERE user_id = %s", (uid,))}
        assert linhas == {
            ("compras", "/entrada/parcelas/lista"): (None, 2, True),
            ("compras", "/entrada"): ("Notas", 0, False),
            ("catalogo", "/estoque/movimentos"): (None, 1, True),
            ("configuracoes", "/sincronizacao?ver=todos"): ("Tudo", 1, False),
            ("compras", "/dfe?aba=erros"): (None, 9, False),
        }
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM settings_menu_usuario WHERE user_id = %s", (uid,))


def test_quem_escondia_um_item_da_entrada_continua_sem_ver_em_compras(web, conn):
    uid = _admin(conn)
    with conn.transaction():
        conn.execute("DELETE FROM settings_menu_usuario WHERE user_id = %s", (uid,))
        conn.execute("INSERT INTO settings_menu_usuario (user_id, app_key, chave, posicao, oculto) "
                     "VALUES (%s, 'entrada', '/entrada/parcelas/lista', 2, true)", (uid,))
        conn.execute(MIGRACAO.read_text(encoding="utf-8"))
    try:
        assert "/entrada/parcelas/lista" not in _menu(web.get("/compras").text)
        assert "/entrada" in _menu(web.get("/compras").text)
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM settings_menu_usuario WHERE user_id = %s", (uid,))
