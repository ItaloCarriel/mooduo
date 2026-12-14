"""Webhook da 99Food: só guarda o evento na quarentena; 404 com o módulo desinstalado."""

import json


def _estado(conn, estado):
    conn.execute("UPDATE mooduo_module_state SET state = %s WHERE name = 'mooduo_food99'", (estado,))


def _quarentena_contem(db, texto):
    with db.init_pool().connection() as conn:
        with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
            conn.execute("SELECT set_config('mooduo.food99_sistema', '1', true)")
            return conn.execute("SELECT count(*) FROM food99_evento_quarentena WHERE corpo = %s", (texto,)).fetchone()[0]


def test_webhook_food99_so_guarda_com_modulo_instalado(database, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        anterior = conn.execute("SELECT state FROM mooduo_module_state WHERE name = 'mooduo_food99'").fetchone()
    assert anterior is not None, "mooduo_food99 precisa estar registrado no banco de teste"

    corpo = json.dumps({"evento": "orderNew", "teste": "webhook-food99-captura"})
    try:
        with TestClient(app) as c:
            with db.init_pool().connection() as conn:
                _estado(conn, "uninstalled")
            assert c.post("/integracoes/99food/webhook", content=corpo).status_code == 404

            with db.init_pool().connection() as conn:
                _estado(conn, "installed")
            r = c.post("/integracoes/99food/webhook", content=corpo, headers={"User-Agent": "99food-teste"})
            assert r.status_code == 200 and r.json() == {"ok": True}
            assert _quarentena_contem(db, corpo) == 1

            grande = "x" * (1024 * 1024 + 1)
            assert c.post("/integracoes/99food/webhook", content=grande).status_code == 413
    finally:
        with db.init_pool().connection() as conn:
            _estado(conn, anterior[0])
