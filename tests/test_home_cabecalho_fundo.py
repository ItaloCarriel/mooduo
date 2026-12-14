"""Home: a área da direita do cabeçalho (sincronização, empresa, avatar) fica com o fundo da página.

Pedido do Italo em 08/12: na tela inicial o chip "Tudo sincronizado", o seletor da empresa e o avatar apareciam
numa faixa branca sobre o fundo cinza. A barra da home já é transparente (mooduo.css); a faixa vinha do
``.o-systray`` com ``--mooduo-surface`` em menu_topo.css. Nas outras telas a barra é branca e o fundo continua.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
STATIC = RAIZ / "mooduo" / "web" / "static"
MENU_TOPO = (STATIC / "menu_topo.css").read_text("utf-8")
MOODUO = (STATIC / "mooduo.css").read_text("utf-8")


def _regra(css: str, seletor: str) -> str:
    m = re.search(r"^\s*" + re.escape(seletor) + r"\s*\{([^}]*)\}", css, re.M)
    assert m, f"regra {seletor!r} não encontrada"
    return m.group(1)


def test_systray_transparente_na_home():
    assert re.search(r"background:\s*transparent", _regra(MENU_TOPO, "body.o-home .o-systray"))
    assert re.search(r"background:\s*transparent", _regra(MOODUO, "body.o-home .o-navbar"))


def test_systray_continua_com_fundo_nas_outras_telas():
    assert re.search(r"background:\s*var\(--mooduo-surface\)", _regra(MENU_TOPO, ".o-systray"))


def test_chip_de_sincronizacao_mantem_a_cor_de_estado():
    assert re.search(r"color:\s*var\(--mooduo-success\)", _regra(MOODUO, ".o-sync-ok"))  # sem pílula: só a cor do texto


@pytest.fixture()
def admin(database):
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        yield c


def test_home_responde_com_o_cabecalho(admin):
    r = admin.get("/")
    assert r.status_code == 200
    html = r.text
    assert re.search(r'<body class="[^"]*\bo-home\b', html)
    assert '<header class="o-navbar">' in html and '<div class="o-systray">' in html
    assert re.search(r'<a class="o-sync o-sync-\w+" href="/sincronizacao" id="sync-pill"', html)
    assert 'class="o-dropdown o-company"' in html and 'class="o-dropdown o-user"' in html
    assert "/static/menu_topo.css" in html
