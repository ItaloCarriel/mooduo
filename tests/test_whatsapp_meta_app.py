"""The installed Meta addon has a native tile and no implicit activation."""
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD
from mooduo.web import app as W


def test_meta_tile_and_native_route(conn):
    modulo = "mooduo_whatsapp"
    assert "whatsapp_meta" not in {a["key"] for a in W.apps_for(set())}
    tile = next(a for a in W.apps_for({modulo}) if a["key"] == "whatsapp_meta")
    assert tile["ready"] and tile["href"] == "/whatsapp-meta"
    anterior = conn.execute("SELECT state FROM mooduo_module_state WHERE name=%s", (modulo,)).fetchone()[0]
    try:
        with conn.transaction():
            conn.execute("UPDATE mooduo_module_state SET state='uninstalled' WHERE name=%s", (modulo,))
        with TestClient(W.app, follow_redirects=False) as client:
            assert client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 303
            assert 'data-app="whatsapp_meta"' not in client.get("/").text
            assert client.get("/whatsapp-meta").status_code == 404
            with conn.transaction():
                conn.execute("UPDATE mooduo_module_state SET state='installed' WHERE name=%s", (modulo,))
            W.carregar_rotas(modulo)
            W.atualizar_modulos_ativos(conn)
            assert 'data-app="whatsapp_meta"' in client.get("/").text
            pagina = client.get("/whatsapp-meta")
            assert pagina.status_code == 303 and pagina.headers["location"].startswith("/whatsapp-meta/")
        with TestClient(W.app, follow_redirects=False) as usuario:
            assert usuario.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 303
            assert 'data-app="whatsapp_meta"' not in usuario.get("/").text
            assert usuario.get("/whatsapp-meta").status_code == 403
    finally:
        with conn.transaction():
            conn.execute("UPDATE mooduo_module_state SET state=%s WHERE name=%s", (anterior, modulo))
        W.atualizar_modulos_ativos(conn)


def test_menu_evolution_no_app_unificado(monkeypatch):
    from mooduo.addons.mooduo_whatsapp import evolution_api as EA

    monkeypatch.setattr(EA, "estado", lambda *_args: "close")
    with TestClient(W.app, follow_redirects=False) as client:
        assert client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 303
        original = W.company_setting
        monkeypatch.setattr(W, "company_setting", lambda ctx, key: "evolution"
                            if key == "servicos.wa_provedor" else original(ctx, key))
        home = client.get("/")
        assert home.status_code == 200
        assert 'href="/whatsapp/evolution" data-app="whatsapp_meta"' in home.text
        assert 'data-app="whatsapp"' not in home.text
        # O menu da central e da tela Evolution mostra ambos os caminhos, sem depender de URL copiada.
        for url in ("/whatsapp-meta/modelos", "/whatsapp/evolution"):
            page = client.get(url)
            assert page.status_code == 200
            assert 'href="/whatsapp/evolution"' in page.text
            assert 'href="/whatsapp/configuracoes"' in page.text
            assert 'href="/whatsapp-meta/modelos"' in page.text
        monkeypatch.setattr(W, "company_setting", lambda ctx, key: "meta"
                            if key == "servicos.wa_provedor" else original(ctx, key))
        assert 'href="/whatsapp-meta" data-app="whatsapp_meta"' in client.get("/").text


def test_nav_whatsapp_preserva_escopo_de_apps():
    apps = W.apps_for({"mooduo_whatsapp"})
    result = W._whatsapp_admin_nav(apps, "evolution")
    central = next(a for a in result if a["key"] == "whatsapp_meta")
    assert "whatsapp" not in {a["key"] for a in result}
    assert central["href"] == "/whatsapp/evolution"
    assert W.current_app("/whatsapp/evolution", result)["key"] == "whatsapp_meta"
    assert W.current_app("/whatsapp-meta/contas", result)["key"] == "whatsapp_meta"
    assert ("Evolution API", "/whatsapp/evolution") in central["menus"]
    assert dict(central["menus"])["Meta API"] == [
        ("Modelos", "/whatsapp-meta/modelos"), ("Mensagens", "/whatsapp-meta/mensagens"),
        ("Contas", "/whatsapp-meta/contas"),
    ]
    assert dict(central["menus"])["Configurações"] == "/whatsapp/configuracoes"
    assert W._whatsapp_admin_nav(W.apps_for(set()), "evolution") == W.apps_for(set())
    # Autoridade vem do filtro anterior: não reintroduz o app administrativo ausente.
    sem_central = [a for a in apps if a["key"] != "whatsapp_meta"]
    assert W._whatsapp_admin_nav(sem_central, "evolution") == sem_central


def test_status_evolution_administrador_empresa_original(monkeypatch, companies):
    from mooduo.addons.mooduo_whatsapp import evolution_web as E

    dados = {"url": "https://exemplo.invalid", "instancia": "loja-sintetica",
             "numero": "", "provedor": "evolution", "chave": "segredo-teste"}
    monkeypatch.setattr(E, "_dados", lambda env: dados)
    consultas = []
    monkeypatch.setattr(E, "_estado", lambda cfg: consultas.append(cfg["instancia"]) or "open")
    monkeypatch.setattr(E, "_chat_disponivel", lambda env: True)
    with TestClient(W.app, follow_redirects=False) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 303
        c.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
        endpoint = "/whatsapp/evolution/status"
        r = c.get(endpoint, params={"empresa": str(companies["A"]), "instancia": "loja-sintetica"})
        assert r.status_code == 200 and r.json() == {"estado": "open", "chat": True}
        assert "no-store" in r.headers["cache-control"] and "segredo-teste" not in r.text
        r = c.get(endpoint, params={"empresa": str(companies["B"]), "instancia": "loja-sintetica"})
        assert r.status_code == 409 and consultas == ["loja-sintetica"]
        assert c.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 303
        r = c.get(endpoint, params={"empresa": str(companies["A"]), "instancia": "loja-sintetica"})
        assert r.status_code == 403 and consultas == ["loja-sintetica"]
