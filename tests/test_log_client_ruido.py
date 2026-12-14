"""Ruído do navegador não vira log (fila de 14/12/2026): beacon do Cloudflare bloqueado (logs 796-913), 502 do proxy
na consulta de fundo /api/sync-status (752-807) e "Script error." de script de outra origem (750)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

BEACON = "não carregou: https://static.cloudflareinsights.com/beacon.min.js/vce701823e78c4301a35b7e07294d87301792088814092"


@pytest.fixture()
def logs_web():
    import mooduo.web.app  # noqa: F401  (carrega o app antes: logs_web é importado por ele)
    from mooduo.web import logs_web as m

    return m


def test_recurso_de_outra_origem_e_ruido(logs_web):
    r = logs_web.ruido_do_navegador({"kind": "resource", "message": BEACON,
                                     "url": "https://app.mooduo.com.br/contas/pagar"}, "app.mooduo.com.br")
    assert r == "recurso de outra origem"


def test_recurso_do_proprio_app_continua_sendo_registrado(logs_web):
    dado = {"kind": "resource", "message": "não carregou: https://app.mooduo.com.br/static/busca.js",
            "url": "https://app.mooduo.com.br/locacao/contratos"}
    assert logs_web.ruido_do_navegador(dado, "app.mooduo.com.br") is None
    # atrás do proxy o Host pode ser o interno: a página do próprio app ainda conta como origem própria
    assert logs_web.ruido_do_navegador(dado, "localhost:8180") is None


def test_502_na_consulta_de_fundo_e_ruido_mas_500_e_acao_nao(logs_web):
    def f(url, status):
        return {"kind": "fetch", "message": f"GET {url} → HTTP {status}",
                "fetch": {"url": url, "method": "GET", "status": status}}

    assert logs_web.ruido_do_navegador(f("/api/sync-status", 502), "x") == "gateway em consulta de fundo"
    assert logs_web.ruido_do_navegador(f("/api/sync-status?t=1", 504), "x") == "gateway em consulta de fundo"
    assert logs_web.ruido_do_navegador(f("/api/sync-status", 500), "x") is None       # bug do app: registra
    assert logs_web.ruido_do_navegador(f("/vendas/1/confirmar", 502), "x") is None    # ação da pessoa: registra


def test_script_error_sem_arquivo_e_ruido(logs_web):
    assert logs_web.ruido_do_navegador({"kind": "error", "message": "Script error.", "source": "", "line": 0}, "x")
    assert logs_web.ruido_do_navegador({"kind": "error", "message": "TypeError: x is null",
                                        "source": "https://app/static/mooduo.js"}, "x") is None


def test_endpoint_responde_ok_e_nao_grava_o_ruido(logs_web, conn):
    from mooduo.web.app import app

    logs_web._HITS.clear()
    antes = conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE mensagem LIKE '%cloudflareinsights%'").fetchone()[0]
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/log/client", json={"kind": "resource", "message": BEACON, "url": "http://testserver/contas"})
    logs_web._HITS.clear()
    assert r.status_code == 200 and r.json().get("ignorado")
    depois = conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE mensagem LIKE '%cloudflareinsights%'").fetchone()[0]
    assert depois == antes
