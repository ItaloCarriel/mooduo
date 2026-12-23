"""Consulta as URLs do menu via ASGI, sem banco e sem sessão de produção."""
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from mooduo.web import app as A
from mooduo.web import ponto_cadastros_web, records


@pytest.mark.parametrize(("cadastro", "modelo"), [
    ("jornadas", "ponto.jornada"), ("vinculos", "ponto.vinculo"),
])
def test_menu_chega_ao_motor_de_cadastros_sem_passar_pelo_studio(monkeypatch, cadastro, modelo):
    api = FastAPI()
    api.include_router(records.router)
    api.include_router(ponto_cadastros_web.router, dependencies=[Depends(A._exigir_modulo("mooduo_ponto"))])
    monkeypatch.setattr(A, "_modulos_ativos", {"mooduo_ponto"})
    monkeypatch.setattr(records, "list_page", lambda request, model, q, f, g, view, offset: JSONResponse(
        {"model": model, "busca": q, "filtros": f, "vista": view}))
    monkeypatch.setattr(records, "form_new", lambda request, model: JSONResponse({"novo": model}))
    monkeypatch.setattr(records, "load_context", lambda _: {})
    monkeypatch.setattr(records, "toast", lambda *_: None)
    base = f"/ponto/cadastros/{cadastro}"
    with TestClient(api) as cliente:
        resposta = cliente.get(base, params={"q": "Equipe", "f": "ativos", "view": "kanban"})
        assert resposta.status_code == 200
        assert resposta.json() == {"model": modelo, "busca": "Equipe", "filtros": ["ativos"], "vista": "kanban"}
        assert cliente.get(base + "/novo").json() == {"novo": modelo}
        assert cliente.get(f"/x/{modelo}", follow_redirects=False).status_code == 303
        monkeypatch.setattr(A, "_modulos_ativos", set())
        assert cliente.get(base).status_code == 404


def test_cadastros_no_ponto_preservam_login_e_permissao_do_motor(monkeypatch):
    api = FastAPI()
    api.include_router(ponto_cadastros_web.router)
    base = "/ponto/cadastros/jornadas"

    def login(_):
        raise HTTPException(401)

    def sem_consulta(_):
        pytest.fail("Sem permissão o motor não deve consultar registros")

    monkeypatch.setattr(records, "env_of", sem_consulta)
    monkeypatch.setattr(records, "load_context", login)
    monkeypatch.setattr(records, "toast", lambda *_: None)
    with TestClient(api) as cliente:
        assert cliente.get(base).status_code == 401
        monkeypatch.setattr(records, "load_context", lambda _: {"user": {"is_admin": False}})
        resposta = cliente.get(base, follow_redirects=False)
        assert (resposta.status_code, resposta.headers["location"]) == (303, "/configuracoes")
