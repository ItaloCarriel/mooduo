"""Formulário genérico marca os campos obrigatórios com asterisco (classe .o-req, já existente no CSS)."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_obrigatorio_tem_asterisco_e_opcional_nao(web):
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    html = web.get("/produtos/novo").text
    # título (nome) e código são obrigatórios na ficha do produto
    titulo = re.search(r'class="o-title-label">(.*?)</label>', html, re.S)
    assert titulo and 'class="o-req"' in titulo.group(1)
    sku = re.search(r'<label for="f-sku"[^>]*>(.*?)</label>', html, re.S)
    assert sku and 'class="o-req"' in sku.group(1)
    # campo opcional sem asterisco
    m = re.search(r'<label for="f-gtin"[^>]*>(.*?)</label>', html, re.S)
    assert m and "o-req" not in m.group(1)
