"""GET /catalogo é o prefixo do app Catálogo e deve abrir a lista de produtos."""

from fastapi.testclient import TestClient
import pytest


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_catalogo_redirige_para_produtos(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.get("/catalogo", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/produtos"


def test_catalogo_sem_login_também_redirige(web):
    r = web.get("/catalogo", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/produtos"


def test_telas_de_tabela_em_catalogo_continuam_no_ar(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    assert web.get("/catalogo/ncm").status_code == 200
    assert web.get("/catalogo/linhas").status_code == 200
