"""Descartar no formulário de cadastro: abandona o que não foi salvo e volta à tela anterior.

Não grava nada e não apaga o registro: o botão é um link para a lista (fallback) e o mooduo.js volta no
histórico quando o usuário veio de outra tela do sistema."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

JS = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "mooduo.js"


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


def _descartar(html: str) -> str:
    m = re.search(r'<a class="o-btn o-btn-secondary" href="([^"]*)" data-descartar>Descartar</a>', html)
    assert m, "botão Descartar sumiu do formulário"
    return m.group(1).replace("&amp;", "&")


def test_descartar_volta_para_a_lista_sem_salvar_nem_apagar(web):
    assert _descartar(web.get("/clientes/novo").text).split("?")[0] == "/clientes"
    r = web.post("/clientes", data={"nome": "Cliente Descartar Teste", "telefone": "(92) 98888-0001"})
    cid = str(r.url).rsplit("/", 1)[-1]
    try:
        href = _descartar(web.get(f"/clientes/{cid}").text)
        assert href.split("?")[0] == "/clientes"          # volta à lista/kanban, não recarrega o próprio cadastro
        assert web.get(href).status_code == 200
        # seguir o Descartar não grava nem apaga: o cadastro continua igual
        ficha = web.get(f"/clientes/{cid}")
        assert ficha.status_code == 200 and "Cliente Descartar Teste" in ficha.text and "98888-0001" in ficha.text
    finally:
        web.post(f"/clientes/{cid}/arquivar")


def test_js_do_descartar_volta_no_historico():
    js = JS.read_text(encoding="utf-8")
    bloco = js[js.index('a[data-descartar]'):][:900]
    assert "history.back()" in bloco and "document.referrer" in bloco and "location.origin" in bloco
