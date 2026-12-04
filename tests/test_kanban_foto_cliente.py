"""Kanban de Clientes: com foto no cadastro, o cartão mostra a foto no lugar das iniciais; sem foto, as iniciais ficam."""

import base64
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD

# PNG 1x1 válido
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _cartao(html: str, nome: str) -> str:
    for m in re.finditer(r'<a class="o-kanban-record[^"]*"[^>]*>(.*?)</a>\s*(?=<a class="o-kanban-record|</div>|</section>)', html, re.S):
        if nome in m.group(1):
            return m.group(1)
    raise AssertionError(f"cartão de {nome} não encontrado")


def test_kanban_de_clientes_mostra_foto_e_esconde_iniciais(web, make_env):
    with make_env("A", rollback=False) as env:
        com = env["core.parceiro"].create({"nome": "Kfoto Com Foto", "tipo_pessoa": "fisica", "eh_cliente": True, "foto": PNG})
        sem = env["core.parceiro"].create({"nome": "Kfoto Sem Foto", "tipo_pessoa": "fisica", "eh_cliente": True})
    try:
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        html = web.get("/clientes?view=kanban&q=Kfoto").text
        c = _cartao(html, "Kfoto Com Foto")
        assert f'src="/imagem/core.parceiro/{com.id}/foto"' in c and "o-avatar-img" in c
        assert 'o-avatar-tone' not in c and ">KC<" not in c and ">KF<" not in c   # sem as iniciais
        s = _cartao(html, "Kfoto Sem Foto")
        assert "o-avatar-img" not in s and re.search(r'<span class="o-avatar o-avatar-xl o-avatar-tone-\d">KF</span>', s)
        img = web.get(f"/imagem/core.parceiro/{com.id}/foto")
        assert img.status_code == 200 and img.headers["content-type"].startswith("image/png")
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM core_parceiro WHERE id = ANY(%s)", ([com.id, sem.id],))
