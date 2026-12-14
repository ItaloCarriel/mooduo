"""A tela de cadastro das promoções da tela de descanso tem rota (antes, /restaurante/promocoes dava 404).

Sem sessão, a rota existente manda para o login (303); a rota inexistente responde 404.
"""


def test_cadastro_de_promocoes_tem_rota():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        r = cli.get("/restaurante/promocoes", follow_redirects=False)
        assert r.status_code in (200, 303)
