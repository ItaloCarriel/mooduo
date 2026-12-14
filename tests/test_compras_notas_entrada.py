"""Notas recebidas e Entrada de mercadoria dentro de Compras: sem ícone na tela inicial, menus em Compras.

Pedido do Italo em 04/12 (18:46): as notas fiscais recebidas e a entrada de mercadoria vão para o módulo de Compras,
como menu. Mesmo padrão do Estoque dentro do Catálogo (PR #147): ``dentro_de`` no app, ver _apps_dentro_de_outro.
"""

from __future__ import annotations

import re

import pytest

MODULOS = {"mooduo_core", "mooduo_fatura", "mooduo_dfe", "mooduo_entrada"}


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _compras(apps):
    return next(a for a in apps if a["key"] == "compras")


# ---------------------------------------------------------------------------------------------------- grade e menus
def test_notas_e_entrada_saem_da_grade_e_viram_menus_de_compras():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for(MODULOS))
    chaves = [a["key"] for a in novos]
    assert "dfe" not in chaves and "entrada" not in chaves and "compras" in chaves
    menus = dict(_compras(novos)["menus"])
    assert menus["Notas recebidas"] == [("NF-e recebidas", "/dfe?aba=nfe"), ("CT-e tomados", "/dfe?aba=cte"),
                                        ("Resumos e eventos", "/dfe?aba=resumos"), ("Erros", "/dfe?aba=erros")]
    assert menus["Entrada de mercadoria"] == [("Notas de entrada", "/entrada"),
                                              ("Conferências", "/entrada/conferencias/lista"),
                                              ("Contas a pagar", "/entrada/parcelas/lista")]
    # as Tabelas da Entrada sobem para Compras › Configurações (junto da Configuração de etiqueta, como em produção):
    # a navbar desenha um nível de submenu, não dois
    assert menus["Configurações"] == [("Configuração de etiqueta", "/cadastros/etiquetas"),
                                      ("CFOP", "/entrada/tabelas/cfops"), ("CFOP de entrada", "/entrada/tabelas/cfop")]
    for _l, href in _compras(novos)["menus"]:
        assert isinstance(href, str) or all(isinstance(sh, str) for _sl, sh in href)
    assert [m[0] for m in _compras(novos)["menus"]] == ["Pedidos de compra", "Recebimentos", "Notas recebidas",
                                                        "Entrada de mercadoria", "Devoluções de compra", "Configurações"]


def test_menu_ativo_funciona_nas_telas_de_compras():
    A = _web()
    compras = _compras(A._apps_dentro_de_outro(A.apps_for(MODULOS)))
    for caminho in ("/compras", "/dfe", "/entrada/tabelas/cfop"):
        req = type("R", (), {"url": type("U", (), {"path": caminho, "query": ""})(),
                             "query_params": {}})()
        A.active_menu(req, compras["menus"])                       # não quebra com os submenus novos


@pytest.mark.parametrize("caminho", ["/dfe", "/dfe/qualquer", "/entrada", "/entrada/conferencias/lista",
                                     "/entrada/parcelas/lista", "/entrada/tabelas/cfop"])
def test_as_telas_de_notas_e_entrada_abrem_no_app_compras(caminho):
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for(MODULOS))
    assert A.current_app(caminho, novos)["key"] == "compras"


def test_os_menus_de_notas_e_entrada_nao_ganham_app_porque_as_telas_sao_de_compras():
    A = _web()
    no_app = dict(A._menus_no_app(_compras(A._apps_dentro_de_outro(A.apps_for(MODULOS)))))
    assert all("app=" not in h for _l, h in no_app["Notas recebidas"] + no_app["Entrada de mercadoria"])


def test_sem_o_modulo_o_menu_nao_aparece_em_compras():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for({"mooduo_core", "mooduo_fatura"}))
    rotulos = [m[0] for m in _compras(novos)["menus"]]
    assert "Notas recebidas" not in rotulos and "Entrada de mercadoria" not in rotulos
    assert "dfe" not in [a["key"] for a in novos] and "entrada" not in [a["key"] for a in novos]


def test_sem_compras_na_lista_notas_e_entrada_continuam_onde_estao():
    A = _web()
    sem_compras = [a for a in A.apps_for(MODULOS) if a["key"] in ("dfe", "entrada")]
    assert [a["key"] for a in A._apps_dentro_de_outro(sem_compras)] == ["dfe", "entrada"]


def test_estoque_continua_dentro_do_catalogo():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for({"mooduo_core", "mooduo_estoque", "mooduo_catalogo"}))
    catalogo = next(a for a in novos if a["key"] == "catalogo")
    assert ("Estoque", [("Saldo", "/estoque"), ("Movimentos", "/estoque/movimentos")]) in catalogo["menus"]


def test_a_guarda_de_modulo_continua_valendo_para_os_enderecos_antigos():
    A = _web()
    from mooduo.web.guarda_modulos import modulo_do_caminho

    assert modulo_do_caminho("/dfe", A.APPS) == "mooduo_dfe"
    assert modulo_do_caminho("/entrada/conferencias/lista", A.APPS) == "mooduo_entrada"


# ----------------------------------------------------------------------------------------------------------- web
@pytest.fixture()
def admin():
    """Administrador do sistema: vê todos os apps, então a navbar e a grade mostram tudo o que está instalado."""
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        yield c


def test_home_nao_mostra_os_icones_de_notas_e_entrada(admin):
    r = admin.get("/")
    assert r.status_code == 200 and 'data-app="compras"' in r.text
    assert 'data-app="dfe"' not in r.text and 'data-app="entrada"' not in r.text


@pytest.mark.parametrize("rota", ["/dfe", "/dfe?aba=cte", "/entrada", "/entrada/parcelas/lista",
                                  "/entrada/tabelas/cfops"])
def test_rotas_antigas_respondem_dentro_de_compras(admin, rota):
    r = admin.get(rota, follow_redirects=False)
    assert r.status_code == 200, r.status_code
    assert 'data-app="compras"' in r.text, re.findall(r"<body[^>]*>|o-menu-brand[^<]*", r.text)
    for submenu in ("Notas recebidas", "Entrada de mercadoria", "Configurações"):
        assert f"<summary>{submenu} " in r.text, submenu


def test_conferencias_somem_de_compras_quando_a_conferencia_esta_desligada(admin, monkeypatch):
    A = _web()
    original = A.company_setting
    monkeypatch.setattr(A, "company_setting",
                        lambda ctx, key: False if key == "entrada.habilitar_conferencia" else original(ctx, key))
    t = admin.get("/compras").text
    assert 'data-app="compras"' in t and 'href="/entrada/parcelas/lista"' in t
    assert 'href="/entrada/conferencias/lista"' not in t


def test_conferencias_aparecem_em_compras_quando_a_conferencia_esta_ligada(admin, monkeypatch):
    A = _web()
    original = A.company_setting
    monkeypatch.setattr(A, "company_setting",
                        lambda ctx, key: True if key == "entrada.habilitar_conferencia" else original(ctx, key))
    assert 'href="/entrada/conferencias/lista"' in admin.get("/compras").text
