"""Cada usuário personaliza o menu dos apps: mostrar, renomear e reordenar."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c
        c.post("/conta/menus/restaurar", data={"app": "frete"})


def _campos(html):
    return re.findall(r'name="k-(\d+)" value="([^"]+)"', html)


def _menu(html):
    nav = re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)
    return re.findall(r'<a [^>]*href="([^"]+)"[^>]*>([^<]+)</a>', nav)


def test_pagina_lista_os_itens_do_app_e_o_botao_no_menu_do_usuario(web):
    assert "Personalizar menus" in web.get("/frete/viagens").text
    h = web.get("/conta/menus?app=frete")
    assert h.status_code == 200 and "/frete/veiculos" in h.text and "Salvar menu de Frete" in h.text


def test_ocultar_renomear_e_reordenar_valem_so_para_o_usuario(web):
    h = web.get("/conta/menus?app=frete").text
    dados = {"app": "frete"}
    for n, chave in _campos(h):
        dados["k-" + n] = chave
        dados["p-" + n] = n
        dados["r-" + n] = ""
        if chave != "/frete/veiculos":                       # tudo à mostra, menos a frota
            dados["v-" + n] = "1"
        if chave == "/frete/condutores":
            dados["r-" + n] = "Motoristas"
            dados["p-" + n] = "-1"                            # vai para o começo
    r = web.post("/conta/menus", data=dados, follow_redirects=False)
    assert r.status_code == 303
    itens = _menu(web.get("/frete/viagens").text)
    hrefs = [h for h, _l in itens]
    assert "/frete/veiculos" not in hrefs
    assert ("/frete/condutores", "Motoristas") in itens          # renomeado
    web.post("/conta/menus/restaurar", data={"app": "frete"})
    assert "/frete/veiculos" in [h for h, _l in _menu(web.get("/frete/viagens").text)]


def test_nao_deixa_esconder_o_menu_inteiro(web):
    h = web.get("/conta/menus?app=frete").text
    dados = {"app": "frete"}
    for n, c in _campos(h):
        dados["k-" + n] = c
        dados["p-" + n] = n                                    # nenhum "v-" = tudo oculto
    web.post("/conta/menus", data=dados, follow_redirects=False)
    assert "/frete/viagens" in [h for h, _l in _menu(web.get("/frete/viagens").text)]
