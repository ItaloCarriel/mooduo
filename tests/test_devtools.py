"""Modo desenvolvedor: a baratinha aparece com ?debug=..., fica na sessão, mostra o contexto da tela e só vale para admin."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from mooduo.web.app import app


def _login(c: TestClient, user: str) -> None:
    c.post("/logout")
    assert c.post("/login", data={"login": user, "senha": "mooduo"}).status_code == 200


def test_baratinha_so_aparece_no_modo_desenvolvedor_e_fica_na_sessao():
    with TestClient(app) as c:
        _login(c, "admin")
        assert "o-debug-btn" not in c.get("/produtos").text
        t = c.get("/produtos?debug=assets%2Ctests").text
        assert "o-debug-btn" in t and "assets,tests" in t and "Sair do modo desenvolvedor" in t
        assert "o-debug-btn" in c.get("/clientes").text            # continua nas outras páginas (sessão)
        assert "o-debug-btn" not in c.get("/produtos?debug=0").text   # ?debug=0 desliga
        assert "o-debug-btn" not in c.get("/produtos").text
        assert "o-debug-btn" in c.get("/produtos?debug=1").text
        assert "o-debug-btn" in c.get("/produtos?debug").text.replace("o-debug-btn", "o-debug-btn")  # bare liga como "1"


def test_menu_da_lista_e_do_formulario_mostra_modelo_visao_e_registro():
    with TestClient(app) as c:
        _login(c, "admin")
        lista = c.get("/produtos?debug=1&view=list").text
        assert "/configuracoes/tecnico/modelos/core.produto" in lista and "Editar visão: Lista" in lista
        assert "Criar visão herdada" in lista and "/studio/acoes?q=core.produto" in lista
        assert "Metadados" not in lista                                # sem registro aberto
        rid = re.findall(r"/produtos/([0-9a-f-]{36})", lista)[0]
        form = c.get(f"/produtos/{rid}").text
        assert "Metadados" in form and "dlg-dev-meta" in form and "dlg-dev-dados" in form
        assert "Editar visão: Formulário" in form and "Permissões de acesso" in form and "Regras de registro" in form
        assert rid in form and "core_produto" in form                  # id e tabela nos metadados


def test_so_administrador_ve_a_baratinha():
    with TestClient(app) as c:
        _login(c, "ana")
        assert "o-debug-btn" not in c.get("/produtos?debug=1").text
        assert "o-debug-btn" not in c.get("/produtos").text
