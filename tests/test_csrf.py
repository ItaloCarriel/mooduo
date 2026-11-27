"""CSRF (mooduo/web/csrf.py): POST sem token dá 403, com token passa, isenções continuam abertas e o campo
csrf_token nunca chega às rotas."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient


def _senha_admin():
    from mooduo import seed

    return getattr(seed, "ADMIN_PASSWORD", None) or seed.DEMO_PASSWORD


def _exigir_ligado(app):
    """No main o middleware entra quando o app.py do WIP do Claude for commitado; até lá estes testes ficam de fora."""
    if not any(getattr(m, "cls", None).__name__ == "CSRFMiddleware" for m in app.user_middleware):
        pytest.skip("CSRF ainda não ligado no mooduo/web/app.py (depende do commit do Claude)")


@pytest.fixture()
def anonimo():
    from mooduo.web.app import app

    _exigir_ligado(app)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.sem_csrf_auto = True
        yield c


@pytest.fixture()
def logado(anonimo):
    r = anonimo.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert anonimo.cookies.get("mooduo_csrf")
    return anonimo


def _token(c):
    return c.cookies.get("mooduo_csrf")


# ------------------------------------------------------------------ app de verdade
def test_post_logado_sem_token_da_403(logado):
    r = logado.post("/conta/tema", data={"tema": "dark", "next": "/"}, follow_redirects=False)
    assert r.status_code == 403 and "desatualizada" in r.text


def test_post_logado_com_token_errado_da_403(logado):
    r = logado.post("/conta/tema", data={"tema": "dark"}, headers={"X-CSRF-Token": "outro"}, follow_redirects=False)
    assert r.status_code == 403


def test_post_com_cabecalho_passa(logado):
    r = logado.post("/conta/tema", data={"tema": "light", "next": "/"}, headers={"X-CSRF-Token": _token(logado)},
                    follow_redirects=False)
    assert r.status_code == 303


def test_post_com_campo_do_formulario_passa(logado):
    r = logado.post("/conta/tema", data={"csrf_token": _token(logado), "tema": "system", "next": "/"},
                    follow_redirects=False)
    assert r.status_code == 303


def test_api_json_sem_token_responde_json(logado):
    r = logado.post("/pdv/caixa", json={}, headers={"accept": "application/json"}, follow_redirects=False)
    assert r.status_code == 403 and r.json()["ok"] is False


def test_outra_origem_e_recusada_mesmo_com_token_e_no_login(logado, anonimo):
    r = logado.post("/conta/tema", data={"tema": "dark"}, follow_redirects=False,
                    headers={"X-CSRF-Token": _token(logado), "Origin": "https://site-de-fora.example"})
    assert r.status_code == 403
    r = anonimo.post("/login", data={"login": "admin", "senha": "x"}, follow_redirects=False,
                     headers={"Origin": "https://site-de-fora.example"})
    assert r.status_code == 403
    r = anonimo.post("/login", data={"login": "admin", "senha": "x"}, follow_redirects=False,
                     headers={"Referer": "https://site-de-fora.example/pagina"})
    assert r.status_code == 403


def test_mesma_origem_passa(logado):
    r = logado.post("/conta/tema", data={"tema": "dark", "next": "/"}, follow_redirects=False,
                    headers={"X-CSRF-Token": _token(logado), "Origin": "http://testserver"})
    assert r.status_code == 303


def test_sem_login_nao_pede_token(anonimo):
    r = anonimo.post("/conta/tema", data={"tema": "dark"}, follow_redirects=False)
    assert r.status_code != 403


def test_isencoes_sem_token(logado):
    assert logado.post("/api/log/client", json={"kind": "error", "message": "teste csrf"}).status_code == 200
    r = logado.post("/pdv/api/sincronizar", json={"vendas": []})
    assert r.status_code != 403
    r = logado.post("/api/v1/servicos/os/00000000-0000-0000-0000-000000000000/situacao",
                    headers={"Authorization": "Bearer token-invalido"}, json={})
    assert r.status_code != 403
    r = logado.post("/restaurante/terminal/lote", json={"itens": []})
    assert r.status_code != 403
    for url in ("/aprovar/00000000-0000-0000-0000-000000000000/x",
                "/s/loja-que-nao-existe/envio/00000000-0000-0000-0000-000000000000",
                "/m/00000000-0000-0000-0000-000000000000/X1/chamar",
                "/petshop/assinar/00000000-0000-0000-0000-000000000000/X1"):
        r = logado.post(url, data={"nome": "Ana", "mensagem": "oi"}, follow_redirects=False)
        assert r.status_code != 403, url
    # site público em domínio próprio: nem a origem é conferida (o formulário de contato vem do domínio da loja)
    r = logado.post("/s/loja-que-nao-existe/envio/00000000-0000-0000-0000-000000000000", data={"nome": "Ana"},
                    headers={"Origin": "https://loja.exemplo.com.br"}, follow_redirects=False)
    assert r.status_code != 403


def test_token_muda_no_login_e_no_logout(anonimo):
    anonimo.get("/login")
    antes = _token(anonimo)
    assert antes
    anonimo.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    logado = _token(anonimo)
    assert logado and logado != antes
    r = anonimo.post("/logout", follow_redirects=False)
    assert r.status_code == 303
    assert _token(anonimo) not in (None, logado)


def test_paginas_tem_meta_e_script(logado):
    html = logado.get("/").text
    assert '<meta name="csrf-token" content="' + _token(logado) + '"' in html
    assert "/static/csrf.js" in html
    assert logado.get("/static/csrf.js").status_code == 200


def test_macro_csrf_campo():
    from mooduo.web.app import app, templates

    _exigir_ligado(app)
    req = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "session": {"csrf": "abc"}})
    html = templates.env.from_string("{{ csrf_campo() }}|{{ csrf_token() }}").render(request=req)
    assert html == '<input type="hidden" name="csrf_token" value="abc">|abc'


# ------------------------------------------------------------------ middleware isolado (corpo)
@pytest.fixture()
def eco():
    from starlette.middleware.sessions import SessionMiddleware

    from mooduo.web.csrf import CSRFMiddleware

    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.add_middleware(SessionMiddleware, secret_key="teste")

    @app.post("/entrar")
    def entrar(request: Request):
        request.session["uid"] = "u1"
        return {"ok": True}

    @app.post("/eco")
    async def eco_(request: Request):
        form = await request.form()
        arquivos = {k: (v.filename, len(await v.read())) for k, v in form.multi_items() if hasattr(v, "filename")}
        campos = {k: v for k, v in form.multi_items() if not hasattr(v, "filename")}
        return {"campos": campos, "arquivos": arquivos, "tamanho": request.headers.get("content-length")}

    with TestClient(app) as c:
        c.sem_csrf_auto = True
        c.post("/entrar")
        yield c


def test_campo_sai_do_corpo_urlencoded(eco):
    t = eco.cookies.get("mooduo_csrf")
    r = eco.post("/eco", data={"nome": "Ana & Cia", "csrf_token": t, "obs": "a=b"})
    assert r.status_code == 200
    assert r.json()["campos"] == {"nome": "Ana & Cia", "obs": "a=b"}


def test_campo_sai_do_corpo_multipart_com_arquivo(eco):
    t = eco.cookies.get("mooduo_csrf")
    conteudo = b"\x00\x01" * 50000
    r = eco.post("/eco", data={"csrf_token": t, "descricao": "nota"}, files={"arquivo": ("nota.xml", conteudo)})
    assert r.status_code == 200
    j = r.json()
    assert j["campos"] == {"descricao": "nota"} and j["arquivos"] == {"arquivo": ["nota.xml", len(conteudo)]}


def test_cabecalho_e_campo_juntos_o_campo_tambem_sai(eco):
    t = eco.cookies.get("mooduo_csrf")
    r = eco.post("/eco", data={"csrf_token": t, "x": "1"}, headers={"X-CSRF-Token": t})
    assert r.status_code == 200 and r.json()["campos"] == {"x": "1"}


def test_multipart_sem_token_da_403(eco):
    r = eco.post("/eco", data={"descricao": "nota"}, files={"arquivo": ("a.txt", b"x")})
    assert r.status_code == 403


def test_modo_registrar_so_avisa(eco, monkeypatch):
    monkeypatch.setenv("MOODUO_CSRF", "registrar")
    assert eco.post("/eco", data={"x": "1"}).status_code == 200
    monkeypatch.setenv("MOODUO_CSRF", "bloquear")
    assert eco.post("/eco", data={"x": "1"}).status_code == 403
