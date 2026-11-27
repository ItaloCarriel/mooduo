"""POST /api/log/client: aceita o navegador logado e a página de erro, mas com limite, tamanho e origem
(auditoria de 24/11/2026, achado A5)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest
from fastapi.testclient import TestClient

ERRO = {"kind": "error", "message": "TypeError: teste de limite", "line": "12", "col": "x"}


@pytest.fixture()
def logs_web():
    import mooduo.web.app  # noqa: F401  (carrega o app antes: logs_web é importado por ele)
    from mooduo.web import logs_web as m

    return m


@pytest.fixture()
def web(logs_web):
    from mooduo.web.app import app

    logs_web._HITS.clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    logs_web._HITS.clear()


def test_sem_login_aceita_a_tela_de_erro_e_depois_limita(web, logs_web):
    for _ in range(logs_web.MAX_PER_MIN_SEM_LOGIN):
        assert web.post("/api/log/client", json=ERRO).status_code == 200
    assert web.post("/api/log/client", json=ERRO).status_code == 429


def test_logado_tem_limite_proprio_maior(web, logs_web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code in (200, 303)
    for _ in range(logs_web.MAX_PER_MIN_SEM_LOGIN + 1):
        assert web.post("/api/log/client", json=ERRO).status_code == 200


def test_recusa_outra_origem(web):
    r = web.post("/api/log/client", json=ERRO, headers={"origin": "https://site-de-fora.example"})
    assert r.status_code == 403


def test_aceita_a_propria_origem(web):
    r = web.post("/api/log/client", json=ERRO, headers={"origin": "http://testserver"})
    assert r.status_code == 200


def test_recusa_corpo_grande(web, logs_web):
    grande = {**ERRO, "stack": "x" * (logs_web.MAX_CORPO + 10)}
    assert web.post("/api/log/client", json=grande).status_code == 413


def test_linha_e_coluna_viram_numero_ou_vazio(web, conn):
    assert web.post("/api/log/client", json=ERRO).status_code == 200
    det = conn.execute("SELECT detalhe FROM mooduo_log_erro WHERE mensagem = '[error] TypeError: teste de limite' "
                       "ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert det["linha"] == 12 and det["coluna"] is None
