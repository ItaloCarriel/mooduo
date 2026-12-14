"""L2a: listas montadas à mão com busca padrão (ui.searchview) e paginação (ui.pager), 80 por página."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import lista_busca as LB


def test_fatiar_e_offset():
    itens = list(range(200))
    pag, off, lim, total = LB.fatiar(itens, 80)
    assert (pag[0], off, lim, total) == (80, 80, 80, 200)
    assert LB.fatiar(itens, 999)[1] == 160          # passou do fim: última página
    assert LB.fatiar(itens, -5)[1] == 0
    assert LB.fatiar([], 40) == ([], 0, 80, 0)


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


@pytest.mark.parametrize("url", ["/estoque", "/estoque/movimentos", "/financeiro/extratos-bancarios",
                                 "/financeiro/conciliacoes", "/petshop/documentos"])
def test_lista_tem_busca_padrao(web, url):
    r = web.get(url, params={"q": "zz-nao-existe-zz"})
    assert r.status_code == 200, url
    assert "data-searchview" in r.text, url
    assert "zz-nao-existe-zz" in r.text, url               # etiqueta da busca com o termo
    assert 'class="o-search-input"' in r.text


def test_estoque_filtro_baixo_continua_no_mesmo_link(web):
    r = web.get("/estoque", params={"f": "baixo"})
    assert r.status_code == 200 and "Estoque baixo" in r.text
    assert web.get("/estoque", params={"offset": "abc"}).status_code in (200, 303, 307)
