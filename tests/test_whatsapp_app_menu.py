"""Ícone só depois de instalar e acesso administrativo sem abrir outra empresa."""

import uuid

from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from tests.qa_helpers import empresa_isolada, web_qa  # noqa: F401


def test_app_so_aparece_quando_instalado():
    assert all(a["key"] != "whatsapp" for a in W.apps_for({"mooduo_core"}))
    a = next(a for a in W.apps_for({"mooduo_whatsapp"}) if a["key"] == "whatsapp")
    assert a["ready"] and a["href"] == "/whatsapp"
    assert a["menus"] == [("Modelos", "/whatsapp/modelos"), ("Mensagens", "/whatsapp/mensagens"),
                          ("Configuração", "/whatsapp/contas")]


def test_admin_ve_icone_e_secoes():
    with TestClient(W.app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        assert 'href="/whatsapp" data-app="whatsapp"' in c.get("/").text
        for path in ("/whatsapp", "/whatsapp/mensagens", "/whatsapp/modelos", "/whatsapp/contas"):
            r = c.get(path)
            assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert "/configuracoes#sec-whatsapp" in c.get("/whatsapp/contas").text


def test_usuario_sem_papel_administrativo_nao_acessa(web_qa):
    assert 'data-app="whatsapp"' not in web_qa.get("/").text
    assert web_qa.get("/whatsapp/modelos").status_code == 403


def test_modelos_so_da_empresa_ativa(make_env, companies):
    from mooduo.web.whatsapp_web import _modelos

    with make_env("A") as env:
        env.conn.execute(
            "INSERT INTO wa_modelo (id, company_id, tipo, nome_meta, status_meta) VALUES (%s,%s,%s,%s,'APPROVED')",
            (uuid.uuid4(), companies["A"], "teste-menu", "modelo_da_empresa_a"))
        assert "modelo_da_empresa_a" in {m["nome"] for m in _modelos(env)}
    with make_env("B") as env:
        assert "modelo_da_empresa_a" not in {m["nome"] for m in _modelos(env)}
