"""Cookie de sessão Secure (mooduo/web/cookie_seguro.py): o login local em http:// continua funcionando."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from mooduo.web.cookie_seguro import CookieSeguroMiddleware, modo


def _senha_admin():
    from mooduo import seed

    return getattr(seed, "ADMIN_PASSWORD", None) or seed.DEMO_PASSWORD


def _mini_app():
    app = FastAPI()

    @app.get("/x")
    def x():
        resp = PlainTextResponse("ok")
        resp.set_cookie("outro", "1")
        return resp

    @app.middleware("http")
    async def grava(request, call_next):
        request.session["a"] = "b"
        return await call_next(request)

    app.add_middleware(SessionMiddleware, secret_key="teste", same_site="lax")
    app.add_middleware(CookieSeguroMiddleware)
    return app


def _cookies(resp):
    return [v for k, v in resp.headers.multi_items() if k.lower() == "set-cookie"]


def _sessao(resp):
    return [c for c in _cookies(resp) if c.startswith("session=")][0]


@pytest.mark.parametrize("valor,esperado", [
    (None, "auto"), ("auto", "auto"), ("", "auto"), ("qualquer", "auto"),
    ("1", "sempre"), ("true", "sempre"), ("Sempre", "sempre"), ("0", "nunca"), ("nunca", "nunca")])
def test_modo(monkeypatch, valor, esperado):
    if valor is None:
        monkeypatch.delenv("MOODUO_COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("MOODUO_COOKIE_SECURE", valor)
    assert modo() == esperado


def test_auto_em_http_nao_marca_secure(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "auto")
    c = _sessao(TestClient(_mini_app(), base_url="http://192.168.100.11:8180").get("/x"))
    assert "secure" not in c.lower()
    assert "httponly" in c.lower() and "samesite=lax" in c.lower()


def test_auto_em_https_marca_secure_so_na_sessao(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "auto")
    r = TestClient(_mini_app(), base_url="https://cloud.exemplo").get("/x")
    assert "; Secure" in _sessao(r)
    assert "httponly" in _sessao(r).lower() and "samesite=lax" in _sessao(r).lower()
    assert "secure" not in [c for c in _cookies(r) if c.startswith("outro=")][0].lower()


def test_auto_com_proxy_https_marca_secure(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "auto")
    r = TestClient(_mini_app(), base_url="http://app:8080").get("/x", headers={"X-Forwarded-Proto": "https"})
    assert "; Secure" in _sessao(r)


def test_sempre_marca_secure_mesmo_em_http(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "1")
    r = TestClient(_mini_app(), base_url="http://app:8080").get("/x")
    assert _sessao(r).count("Secure") == 1


def test_nunca_nao_marca_nem_em_https(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "0")
    r = TestClient(_mini_app(), base_url="https://cloud.exemplo").get("/x")
    assert "secure" not in _sessao(r).lower()


# ------------------------------------------------------------------ app de verdade: o login local não quebra
def _login(base_url):
    from mooduo.web.app import app

    c = TestClient(app, base_url=base_url, raise_server_exceptions=False)
    r = c.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    return c, r


def test_login_local_http_sem_secure_entra_e_navega(monkeypatch):
    monkeypatch.delenv("MOODUO_COOKIE_SECURE", raising=False)
    c, r = _login("http://192.168.100.11:8180")
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert "secure" not in _sessao(r).lower()
    assert c.get("/", follow_redirects=False).status_code == 200      # o cookie voltou: a sessão vale


def test_login_na_nuvem_marca_secure_e_volta_por_https(monkeypatch):
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "1")
    c, r = _login("https://cloud.exemplo")
    assert r.status_code == 303
    assert "; Secure" in _sessao(r)
    assert c.get("/", follow_redirects=False).status_code == 200
