"""PWA do PDV: manifesto instalável, service worker no escopo certo e tags só nas telas do PDV."""

from __future__ import annotations

import struct
from pathlib import Path

from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD

_STATIC = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static"
_TAGS = ('rel="manifest"', "/pdv/manifest.webmanifest", "/static/pdv_pwa.js", 'name="theme-color"')


def _tamanho_png(caminho: Path) -> tuple[int, int]:
    dados = caminho.read_bytes()
    assert dados.startswith(b"\x89PNG\r\n\x1a\n")
    return struct.unpack(">II", dados[16:24])


def test_manifesto_do_pdv_tem_content_type_nome_escopo_e_icones():
    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.get("/pdv/manifest.webmanifest")
        assert r.status_code == 200
        assert "application/manifest+json" in r.headers["content-type"]
        corpo = r.json()
        assert corpo["name"] == "Mooduo PDV"
        assert corpo["start_url"] == "/pdv/"
        assert corpo["scope"] == "/pdv/"
        assert corpo["display"] == "standalone"
        assert corpo["theme_color"] == "#0B6B57"
        tamanhos = {i["sizes"]: i for i in corpo["icons"]}
        assert "192x192" in tamanhos and "512x512" in tamanhos
        for icon in corpo["icons"]:
            ir = c.get(icon["src"])
            assert ir.status_code == 200, icon["src"]
            if icon["type"] == "image/png":
                assert ir.headers["content-type"].startswith("image/png")
                assert ir.content.startswith(b"\x89PNG\r\n\x1a\n")
            elif icon["type"] == "image/svg+xml":
                assert "svg" in ir.headers["content-type"] or ir.content.startswith(b"<svg")


def test_icones_png_existem_no_tamanho_declarado():
    for nome, lado in (("mooduo-icon-192.png", 192), ("mooduo-icon-512.png", 512),
                       ("mooduo-icon-512-maskable.png", 512)):
        assert _tamanho_png(_STATIC / nome) == (lado, lado)


def test_service_worker_do_pdv_tem_escopo_e_pagina_offline():
    from mooduo.web.app import app

    with TestClient(app) as c:
        sw = c.get("/pdv/sw.js")
        off = c.get("/pdv/offline")
    assert sw.status_code == 200
    assert sw.headers["service-worker-allowed"] == "/pdv/"
    assert "javascript" in sw.headers["content-type"]
    assert "mooduo-pdv-v3" in sw.text
    assert "caches.open" in sw.text
    assert "/pdv/offline" in sw.text
    assert off.status_code == 200
    assert "Sem conexão" in off.text
    assert "Mooduo PDV" in off.text


def test_tags_pwa_aparecem_nas_telas_do_pdv_e_nao_na_home():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        home = c.get("/").text
        for trecho in _TAGS:
            assert trecho not in home, trecho
        js = c.get("/static/pdv_pwa.js").text
        assert "navigator.serviceWorker.register('/pdv/sw.js'" in js
        assert "beforeinstallprompt" in js
        for caminho in ("/pdv?lista=1", "/pdv/", "/pdv/terminais", "/pdv/controle"):
            pag = c.get(caminho)
            assert pag.status_code == 200, caminho
            for trecho in _TAGS:
                assert trecho in pag.text, f"{caminho}: falta {trecho}"
        lista = c.get("/pdv?lista=1")
        if 'href="/pdv/caixa/' in lista.text:
            href = lista.text.split('href="/pdv/caixa/')[1].split('"')[0]
            caixa = c.get(f"/pdv/caixa/{href}")
            if caixa.status_code == 200 and "pc-tela-cheia" in caixa.text:
                for trecho in _TAGS:
                    assert trecho in caixa.text, trecho
