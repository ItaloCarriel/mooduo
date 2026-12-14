"""Celular: o menu do app vira gaveta e as listas viram kanban (ou cartões) — nunca tabela."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


def test_menu_tem_botao_de_gaveta_e_id(web):
    h = web.get("/produtos").text
    assert "data-menu-burger" in h and 'id="o-menu-sections"' in h and 'aria-controls="o-menu-sections"' in h


def test_css_do_celular_nao_esconde_o_menu_sem_alternativa(web):
    css = web.get("/static/mooduo.css").text
    assert "o-menu-open .o-menu-sections" in css          # a gaveta abre o menu
    assert ".o-menu-sections { display: none; }\n}" not in css.replace("\r\n", "\n")   # o antigo "some e pronto"
    assert "@media (max-width: 700px)" in css and ".o-switch-view { display: none; }" in css


def test_celular_prefere_kanban_e_computador_guarda_a_escolha(web):
    web.get("/produtos?view=list")                         # no computador escolhi lista
    assert "o-kanban-record" not in web.get("/produtos").text
    web.cookies.set("o_cel", "1")
    try:
        assert "o-kanban-record" in web.get("/produtos").text            # celular: kanban
        assert "o-kanban-record" not in web.get("/produtos?view=list").text  # escolha explícita via seletor de três opções
        assert "o-kanban-record" in web.get("/produtos").text
    finally:
        web.cookies.set("o_cel", "0")
    assert "o-kanban-record" not in web.get("/produtos").text            # a escolha do computador não mudou


def test_celular_sem_kanban_cai_na_lista_em_cartoes(web):
    web.cookies.set("o_cel", "1")
    try:
        assert web.get("/entrada").status_code == 200          # sem kanban: a lista é a tela, e o CSS a desenha em cartões
        assert web.get("/clientes").status_code == 200
        js = web.get("/static/mooduo.js").text
        # o rótulo de cada célula vem do título da coluna (produção usa td.dataset.label, equivalente ao setAttribute)
        assert 'setAttribute("data-label"' in js or "td.dataset.label = " in js
    finally:
        web.cookies.set("o_cel", "0")


def test_script_do_celular_marca_o_cookie(web):
    h = web.get("/produtos").text
    assert "o_cel=" in h and "max-width: 700px" in h


def test_empresa_e_notificacoes_permanecem_na_barra_no_celular(web):
    web.cookies.set("o_cel", "1")
    try:
        h = web.get("/produtos").text
        assert "Menu de " in h
        assert h.index('o-topbar-notify') < h.index('id="sync-pill"') < h.index('o-dropdown o-company')
        assert h.index('o-dropdown o-company') < h.index('o-topbar-user-name')
        assert 'id="o-user-cel-slot"' not in h
    finally:
        web.cookies.set("o_cel", "0")


def test_menu_de_um_app_nao_salta_para_o_modulo_dono_da_tela(web):
    h = web.get("/frete/viagens").text
    assert "/dfe?aba=cte&amp;app=frete" in h or "/dfe?aba=cte&app=frete" in h      # CT-e recebidas continua no Frete
    assert "/frete/conhecimentos?app=" not in h                                   # tela do próprio app não leva o parâmetro
    h = web.get("/dfe?aba=cte&app=frete").text
    assert 'class="o-menu-brand" href="/frete/viagens">Frete' in h


def test_botoes_do_cabecalho_vao_para_o_menu_acoes_no_celular(web):
    js = web.get("/static/mooduo.js").text
    assert "o-acoes-cel" in js and '"Ações"' in js and "max-width: 700px" in js
    assert ".o-acoes-cel" in web.get("/static/mooduo.css").text


def test_lancar_itens_tem_abas_cardapio_e_comanda(web):
    web.post("/restaurante/mapa/gerar", data={"quantidade": 1, "prefixo": "ZL", "lugares": 2, "por_fileira": 1, "area": "", "nova_area": ""})
    import re

    mapa = web.get("/restaurante/mapa").text
    mid = re.search(r"/restaurante/mapa/mesa/([0-9a-f-]{36})/abrir", mapa).group(1)
    r = web.post(f"/restaurante/mapa/mesa/{mid}/abrir", follow_redirects=False)
    assert r.status_code == 303
    h = web.get(r.headers["location"]).text
    assert 'data-aba="cardapio"' in h and 'data-aba="comanda"' in h and 'id="lc-comanda"' in h


def test_produto_busca_por_nome_e_por_codigos(web):
    web.post("/produtos", data={"nome": "Geleia de cupuaçu ZB", "sku": "ZB-CUP-1", "gtin": "7891234560018", "preco_base": "12,00"})
    assert "Geleia de cupuaçu ZB" in web.get("/produtos?q=cupua%C3%A7u").text            # nome
    assert "Geleia de cupuaçu ZB" in web.get("/produtos?q=ZB-CUP").text                  # código
    assert "Geleia de cupuaçu ZB" in web.get("/produtos?q=7891234560018").text           # código de barras
    cards = web.get("/produtos?view=kanban&q=ZB-CUP").text
    assert "o-k-code" in cards and "ZB-CUP-1" in cards

