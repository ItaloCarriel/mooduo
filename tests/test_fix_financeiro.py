"""Correções da auditoria (SM-47) no Financeiro: menu sem links mortos e endereço de extrato inválido dá 404, não 500."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _login(c):
    from mooduo.seed import ADMIN_PASSWORD

    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200


def test_menu_do_financeiro_nao_tem_link_morto():
    from mooduo.web.app import APPS, app

    fin = next(a for a in APPS if a["key"] == "financeiro")
    hrefs = []
    for _rotulo, destino in fin["menus"]:
        for h in ([destino] if isinstance(destino, str) else [x[1] for x in destino]):
            hrefs.append(h)
    assert "/financeiro/conexoes-bancarias" not in hrefs and "/financeiro/cobrancas-pix" not in hrefs
    with TestClient(app) as c:
        _login(c)
        mortos = [h for h in hrefs if c.get(h, follow_redirects=True).status_code >= 400]
    assert not mortos, mortos


def test_extrato_com_id_invalido_responde_404():
    from mooduo.web.app import app

    with TestClient(app) as c:
        _login(c)
        for u in ("/financeiro/extratos-bancarios/importar", "/financeiro/extratos-bancarios/xyz",
                  "/financeiro/extratos-bancarios/00000000-0000-0000-0000-000000000000"):
            assert c.get(u).status_code == 404, u
