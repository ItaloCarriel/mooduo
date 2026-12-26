"""Recusas de acesso não podem ficar em cache após mudar a sessão."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import HTMLResponse, JSONResponse

from mooduo.web.errors import ErrorMiddleware


@pytest.mark.parametrize("resposta", [HTMLResponse, JSONResponse])
def test_recusa_403_tem_cache_privado(resposta):
    app = FastAPI()
    app.add_middleware(ErrorMiddleware, record_db=False, capture_body=False)

    @app.get("/teste")
    def rota():
        return resposta("Sem permissão.", status_code=403,
                        headers={"Cache-Control": "public, max-age=600"})

    @app.get("/ok")
    def ok():
        return resposta("OK", headers={"Cache-Control": "public, max-age=600"})

    with TestClient(app) as client:
        recusado = client.get("/teste")
        assert recusado.status_code == 403
        assert "Sem permissão." in recusado.text
        assert recusado.headers.get_list("Cache-Control") == ["private, no-store"]
        assert recusado.headers["X-Request-Id"]
        assert client.get("/ok").headers["Cache-Control"] == "public, max-age=600"
