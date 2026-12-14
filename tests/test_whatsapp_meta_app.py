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
