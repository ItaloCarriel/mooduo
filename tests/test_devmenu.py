"""Baratinha nas janelas (modais): menu com as visões e filtros do modelo, só no modo desenvolvedor."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from mooduo.web.app import app

    return TestClient(app)


def _login(c: TestClient, user: str) -> None:
    from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD

    c.post("/logout")
    senha = ADMIN_PASSWORD if user == "admin" else DEMO_PASSWORD
    assert c.post("/login", data={"login": user, "senha": senha}).status_code == 200


def _rotulos(d: dict) -> list[str]:
    return [i.get("rotulo") or "" for i in d["itens"]]


def test_menu_da_baratinha_nas_janelas():
    with _client() as c:
        _login(c, "admin")
        c.get("/produtos?debug=1")
        # janela de busca: lista e busca do modelo
        d = c.get("/dev/menu?model=core.produto&vtype=list").json()
        r = _rotulos(d)
        assert d["model"] == "core.produto" and "Modelo: core.produto" in r and "Campos" in r
        assert any(x.startswith("Editar lista") for x in r) and any(x.startswith("Editar filtros") for x in r)
        assert "Criar visão herdada" in r and "Todas as visões do modelo" in r
        # janela de "Novo" (iframe): o modelo vem do endereço da tela
        assert c.get("/dev/menu?path=/produtos/novo&vtype=form").json()["model"] == "core.produto"
        assert c.get("/dev/menu?path=/financeiro/contas/novo&vtype=form").json()["model"] == "fin.conta"
        # janela de linha: o modelo da linha sai da grade da tela
        assert 'data-child-model="venda.item"' in c.get("/vendas/novo").text
        # modelo ou endereço desconhecido: sem itens
        assert c.get("/dev/menu?model=nao.existe").json()["itens"] == []
        assert c.get("/dev/menu?path=/nada/aqui").json()["itens"] == []
        # modo desenvolvedor desligado: negado
        c.get("/produtos?debug=0")
        assert c.get("/dev/menu?model=core.produto").status_code == 403
        c.get("/produtos?debug=1")
        # quem não é desenvolvedor também não vê
        _login(c, "ana")
        assert c.get("/dev/menu?model=core.produto").status_code == 403
