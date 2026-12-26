"""Site Cloud aprovado: renderer, HTTP e contrato de formulário em ambiente fictício."""
import copy
import os
from pathlib import Path
from uuid import uuid4

import pytest

from mooduo.site_publico import cloud_publicador as P, cloud_intake as I, cloud_layout
from tests.test_site_cloud_publicador import _baseline, _pub


def _completo():
    doc = _pub()
    doc["document"].update({
        "condicoes": [{"titulo": "Condição sintética", "texto": "Sem oferta real."}],
        "representantes": [{"nome": "Representante fictício", "regiao": "RO", "email": "teste@example.invalid", "telefone": ""}],
        "blog": [{"slug": "artigo-teste", "titulo": "Artigo fictício", "resumo": "Resumo de teste", "texto": "Texto integral."}],
        "treinamentos": [{"slug": "guia-teste", "titulo": "Treinamento fictício", "resumo": "Guia", "url": "https://example.invalid/aula"}],
        "secoes": [{"slug": "sobre-teste", "titulo": "Seção fictícia", "texto": "Conteúdo extra."}],
    })
    return doc


@pytest.fixture
def site_cloud(tmp_path, monkeypatch):
    from mooduo.site_publico import app as site

    doc = _completo()
    P.publicar_cloud(_baseline(), tmp_path, buscar=lambda **_: (doc, '"' + "a" * 64 + '"'))
    monkeypatch.setattr(site, "RAIZ", tmp_path)
    monkeypatch.setenv("MOODUO_SITE_CLOUD_ENABLED", "1")
    monkeypatch.setenv("MOODUO_SITE_CLOUD_INTAKE_ENABLED", "1")
    monkeypatch.setattr(I.cloud, "_token", lambda _: "x"*48)
    monkeypatch.setattr(I, "_limite", lambda *_: True)
    enviados = []
    rid = str(uuid4())

    def encaminhar(tipo, dados):
        enviados.append((tipo, copy.deepcopy(dados)))
        return rid

    monkeypatch.setattr(I.cloud, "encaminhar", encaminhar)
    return site.app, enviados, rid


def test_cloud_pagina_http_e_conteudo_exclusivo(site_cloud):
    from fastapi.testclient import TestClient

    app, _, _ = site_cloud
    with TestClient(app, base_url="https://mooduo.com.br") as c:
        for rota, texto in (("/planos", "Condição sintética"), ("/blog", "Artigo fictício"),
                            ("/blog/artigo-teste", "Texto integral."), ("/treinamentos", "Treinamento fictício"),
                            ("/representantes", "Representante fictício"), ("/secoes/sobre-teste", "Conteúdo extra."),
                            ("/suporte", "Abrir chamado")):
            r = c.get(rota)
            assert r.status_code == 200 and texto in r.text, (rota, r.status_code)
            assert "topo-cloud" in r.text and "navegacao-mobile" in r.text
            assert "antigo@example.invalid" not in r.text
        assert c.get("/blog/ausente").status_code == 404
        assert c.get("/cloud-intake.js").status_code == 200
        assert c.get("/cloud-site.css").status_code == 200
        assert "/blog/artigo-teste" in c.get("/sitemap.xml").text
        assert 'data-cloud-tipo="tickets"' in c.get("/suporte").text
        assert c.post("/contato/envio", data={"nome": "Teste"}).status_code == 503
        assert c.get("/cloud-revision.json").status_code == 404


def test_layout_aprovado_roundtrip_privado(tmp_path):
    p = tmp_path / "layout.json"
    baseline = _baseline()
    sha = cloud_layout.exportar(baseline, p)
    assert p.stat().st_mode & 0o077 == 0
    assert b"antigo@example.invalid" not in p.read_bytes() and b"777,77" not in p.read_bytes()
    carregado = cloud_layout.carregar(p, sha)
    assert carregado.paginas == baseline.paginas
    with pytest.raises(ValueError):
        cloud_layout.carregar(p, "0"*64)
    with pytest.raises(FileExistsError):
        cloud_layout.exportar(baseline, p)


@pytest.mark.skipif(not os.environ.get("MOODUO_TEST_CHROMIUM"), reason="Chromium opt-in")
@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_chamado_navegador_real_cloud(site_cloud, viewport):
    from fastapi.testclient import TestClient
    from playwright.sync_api import expect, sync_playwright

    app, enviados, rid = site_cloud
    with TestClient(app, base_url="https://mooduo.com.br") as c, sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ["MOODUO_TEST_CHROMIUM"], args=["--no-sandbox"])
        page = b.new_page(viewport=viewport)
        def interceptar(route):
            req = route.request
            if not req.url.startswith("https://mooduo.com.br/"):
                route.abort()
                return
            r = c.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
            route.fulfill(status=r.status_code, headers=dict(r.headers), body=r.content)
        page.route("**/*", interceptar)
        destino = os.environ.get("MOODUO_SITE_PREVIEW_DIR")
        if destino:
            Path(destino).mkdir(parents=True, exist_ok=True)
        for rota in ("/", "/planos", "/blog", "/treinamentos", "/representantes", "/suporte"):
            page.goto("https://mooduo.com.br" + rota)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), rota
            if destino:
                nome = rota.strip("/") or "home"
                page.screenshot(path=str(Path(destino) / f"{nome}-{viewport['width']}.png"), full_page=True)
        page.goto("https://mooduo.com.br/suporte")
        page.locator('form.cloud-intake button[type="submit"]').wait_for()
        expect(page.locator('form.cloud-intake button[type="submit"]')).to_be_enabled(timeout=10000)
        assert page.locator("h1").inner_text() == "Atendimento"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_label("Nome", exact=True).fill("Pessoa fictícia")
        page.get_by_label("E-mail", exact=True).fill("teste@example.invalid")
        page.get_by_label("Assunto", exact=True).fill("Chamado sintético")
        page.get_by_label("Mensagem", exact=True).fill("Teste controlado.")
        page.locator('input[name="aceite"]').check()
        page.locator('form.cloud-intake button[type="submit"]').click()
        expect(page.locator(".cloud-intake-status")).to_contain_text("Protocolo:", timeout=10000)
        assert rid in page.locator(".cloud-intake-status").inner_text()
        assert len(enviados) == 1 and enviados[0][0] == "tickets"
        assert enviados[0][1]["nome"] == "Pessoa fictícia"
        page.goto("https://mooduo.com.br/")
        expect(page.locator('form.cloud-intake button[type="submit"]')).to_be_enabled(timeout=10000)
        page.get_by_label("Nome", exact=True).fill("Lead fictício")
        page.get_by_label("E-mail", exact=True).fill("lead@example.invalid")
        page.get_by_label("Mensagem", exact=True).fill("Interesse sintético.")
        page.locator('input[name="aceite"]').check()
        page.locator('form.cloud-intake button[type="submit"]').click()
        expect(page.locator(".cloud-intake-status")).to_contain_text("Protocolo:", timeout=10000)
        assert len(enviados) == 2 and enviados[1][0] == "leads"
        assert enviados[0][1]["idempotency_key"] != enviados[1][1]["idempotency_key"]
        b.close()
