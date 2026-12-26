"""Testes isolados do cadastro de teste, sem rede, e-mail ou provisionamento."""
from __future__ import annotations

import re
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from mooduo.site_publico.app import app
from mooduo.site_publico import trial

REV = {"privacy": "a" * 64, "terms": "b" * 64}
TOKEN = "t" * 64
MODS = frozenset({"mooduo_service", "mooduo_pos_retail"})


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(trial, "configuracao", lambda: (TOKEN, MODS))
    monkeypatch.setattr(trial, "legal", lambda: REV.copy())
    monkeypatch.setattr(trial, "_LIMITES", {})
    chamadas = []

    def transporte(payload, token):
        chamadas.append((payload, token))
        return True

    monkeypatch.setattr(trial, "encaminhar", transporte)
    cli = TestClient(app, base_url=trial.ORIGIN)
    return cli, chamadas


def campos(cli):
    r = cli.get("/teste")
    assert r.status_code == 200
    return {
        "csrf": re.search(r'name="csrf" value="([^"]+)"', r.text).group(1),
        "cnpj": "11.222.333/0001-81", "razao_social": "Empresa Teste",
        "nome_fantasia": "Teste", "municipio": "Porto Velho", "uf": "RO",
        "ramo": "servicos", "modules": "mooduo_service", "nome": "Cliente Fictício",
        "email": "cliente@example.invalid", "telefone": "(69) 99999-0000", "aceite": "1",
    }


def test_trial_desabilitado_por_padrao(monkeypatch):
    monkeypatch.delenv("MOODUO_SITE_TRIAL_ENABLED", raising=False)
    cli = TestClient(app, base_url=trial.ORIGIN)
    assert cli.get("/teste").status_code == 503
    assert cli.post("/teste", data={}).status_code == 503


def test_formulario_e_contrato(web):
    cli, chamadas = web
    f = campos(cli)
    r = cli.post("/teste", data=f, headers={"Origin": trial.ORIGIN})
    assert r.status_code == 202
    assert "Confira seu e-mail" in r.text
    assert "cliente@example.invalid" not in r.text and TOKEN not in r.text
    assert r.headers["cache-control"] == "no-store"
    assert len(chamadas) == 1
    payload, token = chamadas[0]
    assert token == TOKEN
    assert payload["company"]["cnpj"] == "11222333000181"
    assert payload["owner"] == {"nome": "Cliente Fictício", "email": "cliente@example.invalid"}
    assert payload["modules"] == ["mooduo_service"]
    assert payload["consent_revision"] == REV
    assert UUID(payload["idempotency_key"]).version == 4
    assert UUID(payload["idempotency_key"]).hex == payload["idempotency_key"]


@pytest.mark.parametrize("campo,valor", [
    ("cnpj", "00000000000000"), ("email", "inválido"), ("modules", "mooduo_mcp"),
    ("ramo", "desconhecido"), ("uf", "XX"), ("aceite", ""), ("website", "bot"),
])
def test_dados_invalidos_sem_transporte(web, campo, valor):
    cli, chamadas = web
    f = campos(cli)
    f[campo] = valor
    assert cli.post("/teste", data=f, headers={"Origin": trial.ORIGIN}).status_code == 422
    assert chamadas == []


def test_csrf_origem_e_revisao(web, monkeypatch):
    cli, chamadas = web
    f = campos(cli)
    assert cli.post("/teste", data=f, headers={"Origin": "https://outro.invalid"}).status_code == 403
    monkeypatch.setattr(trial, "legal", lambda: {**REV, "terms": "c" * 64})
    assert cli.post("/teste", data=f, headers={"Origin": trial.ORIGIN}).status_code == 403
    assert chamadas == []


def test_transporte_falhou_sem_confirmacao(web, monkeypatch):
    cli, _ = web
    f = campos(cli)
    monkeypatch.setattr(trial, "encaminhar", lambda *_: False)
    r = cli.post("/teste", data=f, headers={"Origin": trial.ORIGIN})
    assert r.status_code == 503
    assert "Confira seu e-mail" not in r.text


def test_lookup_filtra_dados_do_provedor(web, monkeypatch):
    cli, _ = web
    f = campos(cli)
    monkeypatch.setattr(trial, "consultar_cnpj", lambda _: {
        "razao_social": "Empresa teste", "nome_fantasia": "Teste", "municipio": "Porto Velho",
        "uf": "RO", "email": "privado@example.invalid", "telefone": "69999999999",
    })
    r = cli.post("/teste/cnpj", data={"csrf": f["csrf"], "cnpj": f["cnpj"]},
                 headers={"Origin": trial.ORIGIN})
    assert r.status_code == 200
    assert set(r.json()) == {"razao_social", "nome_fantasia", "municipio", "uf"}


def test_nonce_antigo_forcado_nao_gera_solicitacao_invalida(web):
    cli, chamadas = web
    cli.cookies.set(trial.COOKIE, "n" * 32, domain="mooduo.com.br", path="/")
    f = campos(cli)
    r = cli.post("/teste", data=f, headers={"Origin": trial.ORIGIN})
    assert r.status_code == 202
    assert len(chamadas) == 1
    assert UUID(chamadas[0][0]["idempotency_key"]).version == 4


def test_referrer_policy_preserva_origin_sem_vazar_para_terceiro(web):
    cli, chamadas = web
    r = cli.get("/teste")
    assert r.headers["referrer-policy"] == "same-origin"
    f = campos(cli)
    assert cli.post("/teste", data=f, headers={"Origin": "null"}).status_code == 403
    assert chamadas == []


def test_wizard_chromium_real_opt_in(monkeypatch, tmp_path):
    """Navegador real, servidor e temas reais, origem/rede inteiramente sintéticas."""
    import os
    import shutil
    from pathlib import Path
    from urllib.parse import urlsplit

    exe = os.environ.get("MOODUO_TEST_CHROMIUM")
    if not exe:
        pytest.skip("Configure executável Chromium exclusivo de teste.")
    pw = pytest.importorskip("playwright.sync_api")
    from mooduo.site_publico import app as site
    from mooduo.site_publico.paginas import tema_css

    raiz = tmp_path / "snapshot"
    snap = raiz / "1"
    snap.mkdir(parents=True)
    (raiz / "atual").write_text("1")
    assets = Path(trial.ASSETS)
    shutil.copy(assets / "site.css", snap / "site.css")
    shutil.copytree(assets / "fontes", snap / "fontes")
    (snap / "tema.css").write_text(tema_css(None))
    (snap / "termos.html").write_text("<h1>Termos fictícios</h1>")
    (snap / "privacidade.html").write_text("<h1>Privacidade fictícia</h1>")
    monkeypatch.setattr(site, "RAIZ", raiz)
    monkeypatch.setattr(trial, "configuracao", lambda: (TOKEN, trial.MODULES))
    monkeypatch.setattr(trial, "legal", lambda: REV.copy())
    monkeypatch.setattr(trial, "consultar_cnpj", lambda _: {
        "razao_social": "Empresa de demonstração", "nome_fantasia": "Teste Mooduo",
        "municipio": "Porto Velho", "uf": "RO"})
    chamadas = []
    monkeypatch.setattr(trial, "encaminhar", lambda p, _: chamadas.append(p) or True)
    post_origins = []
    with pw.sync_playwright() as browser:
        b = browser.chromium.launch(executable_path=exe, args=["--headless", "--disable-dev-shm-usage", "--no-sandbox"])
        try:
            for w, h in ((1440, 900), (390, 844)):
                monkeypatch.setattr(trial, "_LIMITES", {})
                cli = TestClient(site.app, base_url=trial.ORIGIN)
                ctx = b.new_context(viewport={"width": w, "height": h})
                page = ctx.new_page()
                erros = []
                page.on("pageerror", lambda e: erros.append(str(e)))

                def route(r):
                    q = r.request
                    u = urlsplit(q.url)
                    if u.scheme != "https" or u.netloc != "mooduo.com.br":
                        return r.abort()
                    headers = {k: v for k, v in q.all_headers().items()
                               if k not in ("host", "content-length", "connection", "accept-encoding")}
                    if q.method == "POST":
                        post_origins.append(headers.get("origin"))
                    res = cli.request(q.method, u.path + ("?" + u.query if u.query else ""),
                                      headers=headers, content=q.post_data_buffer, follow_redirects=False)
                    rh = {k: v for k, v in res.headers.items() if k not in ("content-length", "content-encoding")}
                    return r.fulfill(status=res.status_code, headers=rh, body=res.content)

                page.route("**/*", route)
                page.goto(trial.ORIGIN + "/teste", wait_until="networkidle")
                pw.expect(page.locator('fieldset[data-step="1"]')).to_be_visible()
                pw.expect(page.locator('fieldset[data-step="2"]')).to_be_hidden()
                page.locator("#cnpj").fill("11.222.333/0001-81")
                page.locator("#consultar").click()
                pw.expect(page.locator("#razao_social")).to_have_value("Empresa de demonstração")
                page.locator("#trial-next").click()
                pw.expect(page.locator('fieldset[data-step="2"]')).to_be_visible()
                page.locator("#ramo").select_option("servicos")
                page.locator('[name=modules][value=mooduo_service]').check()
                page.locator("#trial-next").click()
                pw.expect(page.locator('fieldset[data-step="3"]')).to_be_visible()
                page.locator("#nome").fill("Cliente fictício")
                page.locator("#email").fill("cliente@example.invalid")
                page.locator("#telefone").fill("69999990000")
                page.locator("[name=aceite]").check()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.locator("#trial-submit").click()
                pw.expect(page.get_by_role("heading", name="Confira seu e-mail")).to_be_visible()
                assert not erros
                ctx.close()
        finally:
            b.close()
    assert len(chamadas) == 2
    assert post_origins == [trial.ORIGIN] * 4
