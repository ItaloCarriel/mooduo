"""Seguir um link para outro módulo (pedido -> produto) não troca o app da barra, como no Odoo."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from mooduo.web.app import app

    return TestClient(app)


def _login(c: TestClient) -> None:
    from mooduo.seed import ADMIN_PASSWORD

    c.post("/logout")
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200


def _app(html: str) -> str | None:
    m = re.search(r'<body[^>]*data-app="([^"]+)"', html)
    return m.group(1) if m else None


def test_app_de_origem_vale_em_qualquer_registro_e_solta_na_lista():
    with _client() as c:
        _login(c)
        ids = re.findall(r'href="/produtos/([0-9a-f-]{36})"', c.get("/produtos?view=list").text)
        assert len(set(ids)) >= 2
        a, b = list(dict.fromkeys(ids))[:2]
        assert _app(c.get(f"/produtos/{a}").text) == "catalogo"
        assert _app(c.get(f"/produtos/{a}?app=vendas").text) == "vendas"
        assert _app(c.get(f"/produtos/{b}").text) == "vendas"          # seta do cabeçalho / outro registro: continua em Vendas
        assert _app(c.get("/produtos").text) == "catalogo"             # na lista o módulo é o do próprio menu
        assert _app(c.get(f"/produtos/{b}").text) == "catalogo"        # e a origem foi solta
