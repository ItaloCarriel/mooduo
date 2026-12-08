"""Acessos do Restaurante (SM-51): menu, faixa lateral do salão e Painel saem de um só lugar (restaurante_nav.py).

Os nomes e a ordem não podem divergir entre o menu, a faixa e o Painel; cada papel vê o que usa; nenhum link quebra.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import restaurante_nav as NAV


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        yield c


def _hrefs(grupos):
    return [i["href"] for g in grupos for i in g["itens"]]


def _hrefs_do_menu(menus):
    saida = []
    for m in menus:
        if isinstance(m[1], str):
            saida.append(m[1])
        else:
            saida += [h for _, h in m[1]]
    return saida


def _menu_do_app():
    from mooduo.web.app import APPS

    return next(a for a in APPS if a["key"] == "restaurante")["menus"]


def test_menu_do_topo_cobre_exatamente_as_telas_do_nav():
    """Nenhuma tela some do menu nem aparece só nele: o menu do app tem as mesmas telas do nav, sem repetição."""
    do_app = _hrefs_do_menu(_menu_do_app())
    do_nav = _hrefs(NAV.grupos_visiveis(None))
    assert sorted(do_app) == sorted(do_nav)
    assert len(do_nav) == len(set(do_nav))
    assert _hrefs_do_menu(NAV.menus_topo()) == do_nav


def test_grupos_por_fluxo_e_ordem():
    grupos = NAV.grupos_visiveis(None)
    assert [g["nome"] for g in grupos] == ["Operação", "Caixa", "Gestão", "Cadastros"]
    assert [i["nome"] for i in grupos[0]["itens"]] == ["Salão", "Garçom", "Comandas", "Delivery", "Cozinha"]
    teclas = [i["tecla"] for g in grupos for i in g["itens"] if i["tecla"]]
    assert len(teclas) == len(set(teclas))


def test_cada_papel_ve_o_que_usa():
    garcom = NAV.grupos_visiveis(frozenset({"Garçom"}))
    assert [g["nome"] for g in garcom] == ["Operação", "Gestão"]
    assert "/restaurante/caixa" not in _hrefs(garcom) and "/restaurante/gerente" not in _hrefs(garcom)
    assert "/restaurante/terminal" in _hrefs(garcom)
    caixa = _hrefs(NAV.grupos_visiveis(frozenset({"Caixa"})))
    assert "/restaurante/caixa" in caixa and "/restaurante/gerente" not in caixa and "/restaurante/itens" not in caixa
    assert _hrefs(NAV.grupos_visiveis(frozenset({"Gerente"}))) == _hrefs(NAV.grupos_visiveis(None))
    assert NAV.pode_gerencia(None) and NAV.pode_gerencia(frozenset({"Gerente"})) and not NAV.pode_gerencia(frozenset({"Caixa"}))
    assert not NAV.pode_cadastros(frozenset({"Garçom", "Cozinha", "Caixa"}))


def test_faixa_do_salao_segue_o_menu(web):
    """Mesmos nomes, mesma ordem, em grupos; só o Salão destacado."""
    html = web.get("/restaurante/mapa").text
    faixa = html[html.index('class="salao-rail"'):]
    faixa = faixa[:faixa.index("</nav>")]
    links = re.findall(r'<a href="([^"]+)" title="([^"]+)"( aria-current="page")?>.*?<span>([^<]+)</span>', faixa, flags=re.S)
    esperado = [(i["href"], f'{g["nome"]} · {i["nome"]}', i["nome"]) for g in NAV.grupos_visiveis(None, so_trilho=True) for i in g["itens"]]
    assert [(h, t, n) for h, t, _, n in links] == esperado
    assert [h for h, _, atual, _ in links if atual] == ["/restaurante/mapa"]
    assert faixa.count('role="group"') == len(NAV.grupos_visiveis(None, so_trilho=True))
    assert "Resumo da gerência" not in html


def test_painel_e_a_central_de_acessos(web):
    html = web.get("/restaurante/painel").text
    esperado = NAV.grupos_visiveis(None, sem=("painel",))
    titulos = re.findall(r'class="pn-grupo-titulo"[^>]*>([^<]+)<', html)
    assert [t.strip() for t in titulos] == [g["nome"] for g in esperado]
    for h in _hrefs(esperado):
        assert f'href="{h}"' in html
    for i in (i for g in esperado for i in g["itens"] if i["tecla"]):
        assert f'data-tecla="{i["tecla"]}"' in html


@pytest.mark.parametrize("href", _hrefs(NAV.grupos_visiveis(None)))
def test_todo_link_do_menu_abre(web, href):
    assert web.get(href).status_code == 200, href


@pytest.mark.parametrize("href,migalha", [
    ("/restaurante/kds", "Cozinha"), ("/restaurante/delivery", "Delivery"), ("/restaurante/terminal", "Garçom"),
    ("/restaurante/caixa", "Caixa"), ("/restaurante/gerente", "Gerência"), ("/restaurante/mapa", "Salão")])
def test_telas_voltam_ao_painel_com_o_mesmo_nome(web, href, migalha):
    html = web.get(href).text
    assert 'href="/restaurante/painel"' in html
    assert migalha in html
    assert "Resumo da gerência" not in html


def test_gerencia_abre_para_o_papel_gerente():
    """O papel Gerente passa a abrir a tela de Gerência (antes só o administrador)."""
    import inspect

    from mooduo.web import restaurante_web

    assert 'tem_grupo(NAV.CATEGORIA, "Gerente")' in inspect.getsource(restaurante_web.gerente_pagina)


def test_menu_do_topo_segue_o_papel(make_env):
    """O menu do topo recorta pelo papel, como a faixa e o Painel; o APPS global fica intacto."""
    from mooduo.addons.mooduo_settings import acesso_padrao as P
    from mooduo.web.app import APPS, _restringir_apps

    def usuario(env, login, papel):
        u = env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                     "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        gid = env.conn.execute("SELECT id FROM acesso_grupo WHERE categoria='restaurante' AND nome=%s", (papel,)).fetchone()[0]
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))
        env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (gid, u.id))
        return u

    def menu(env, u):
        apps = _restringir_apps(env.conn, u.id, [a for a in APPS if a["key"] == "restaurante"])
        return apps[0]["menus"] if apps else []

    with make_env("A") as env:
        P.garantir(env.conn, [("restaurante", "Restaurante")])
        garcom, caixa, gerente = (usuario(env, f"{p.lower()}.mt", p) for p in ("Garçom", "Caixa", "Gerente"))
        assert _hrefs_do_menu(menu(env, garcom)) == _hrefs(NAV.grupos_visiveis(frozenset({"Garçom"})))
        assert "/restaurante/caixa" not in _hrefs_do_menu(menu(env, garcom))
        assert "/restaurante/gerente" not in _hrefs_do_menu(menu(env, garcom))
        assert [m[0] for m in menu(env, garcom)] == ["Operação", "Painel"]               # Gestão só com o Painel vira link direto
        assert "/restaurante/caixa" in _hrefs_do_menu(menu(env, caixa)) and "/restaurante/gerente" not in _hrefs_do_menu(menu(env, caixa))
        assert [m[0] for m in menu(env, gerente)] == ["Operação", "Caixa", "Gestão", "Cadastros"]
        assert [m[0] for m in _menu_do_app()] == ["Operação", "Caixa", "Gestão", "Cadastros"]        # APPS global intacto
