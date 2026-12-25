"""Prova HTTP do prazo no ERP, sem infraestrutura ou dados reais."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mooduo.web.trial_guard import TrialGuard, instalar_trial_guard, prazo_valido


SLUG = "teste-" + "a" * 32
HOST = SLUG + ".mooduo.com.br"
INICIO = 1700000000
EXPIRA = INICIO + 72 * 3600


def _app():
    app = FastAPI()
    @app.get("/{path:path}")
    def ver(path):
        return {"rota": path}
    return app


def test_http_bloqueio_antes_ativa_expira_ate_com_sessao():
    dados = {}
    agora = [INICIO]
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, ler=lambda: dados, agora=lambda: agora[0])
    with TestClient(app, base_url="https://" + HOST) as c:
        assert c.get("/vendas").status_code == 403
        dados.update(slug=SLUG, inicio=INICIO, expira=EXPIRA)
        assert c.get("/vendas").json() == {"rota": "vendas"}
        assert c.get("/api/relacao").status_code == 200
        assert c.get("/api/pdv/produtos").status_code == 200
        assert c.get("/vendas", headers={"host": "outro.mooduo.com.br"}).status_code == 403
        for rota in ("/integracoes/mcp", "/modulos", "/api/v1", "/configuracoes", "/oauth/authorize", "/api/pdv/produtosfoo", "/.well-known/oauth-protected-resource"):
            assert c.get(rota).status_code == 403
        agora[0] = EXPIRA
        r = c.get("/vendas", cookies={"session": "sintetica"})
        assert r.status_code == 403 and r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("d", [
    {}, {"slug": "outro", "inicio": INICIO, "expira": EXPIRA},
    {"slug": SLUG, "inicio": INICIO, "expira": EXPIRA + 1},
    {"slug": SLUG, "inicio": INICIO + 1, "expira": EXPIRA + 1},
    {"slug": SLUG, "inicio": INICIO, "expira": str(EXPIRA)},
    {"slug": SLUG, "inicio": INICIO, "expira": EXPIRA, "ativo": True},
])
def test_prazo_invalido(d):
    assert not prazo_valido(d, SLUG, INICIO)


def test_erp_normal_nao_muda_e_trial_config_falha_fechada():
    app = _app()
    instalar_trial_guard(app, {})
    assert not app.user_middleware
    env = {"MOODUO_CLOUD_TRIAL": "1", "MOODUO_CLOUD_TENANT": SLUG,
           "MOODUO_AMBIENTE_FISCAL": "homologacao", "MOODUO_SEED_DEMO": "0",
           "MOODUO_RELAY_INTERVAL_SECONDS": "0", "MOODUO_SCHEDULER_INTERVAL_SECONDS": "0",
           "MOODUO_EMAIL_ENVIO_REAL": "0"}
    for chave in env:
        with pytest.raises(RuntimeError):
            instalar_trial_guard(_app(), {**env, chave: "invalido"})
    assert not app.user_middleware
    instalar_trial_guard(app, env)
    assert app.user_middleware[0].cls == TrialGuard
    with pytest.raises(RuntimeError):
        instalar_trial_guard(_app(), {"MOODUO_CLOUD_TENANT": SLUG})


def test_websocket_e_http_sem_tls_negados():
    from starlette.websockets import WebSocketDisconnect
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, ler=lambda: {
        "slug": SLUG, "inicio": INICIO, "expira": EXPIRA}, agora=lambda: INICIO)
    with TestClient(app, base_url="http://" + HOST) as c:
        assert c.get("/vendas").status_code == 403
        with pytest.raises(WebSocketDisconnect) as exc:
            with c.websocket_connect("/ws"):
                pass
        assert exc.value.code == 1008


def test_health_e_restricao_loopback():
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, ler=lambda: {})
    with TestClient(app, base_url="http://127.0.0.1:8080", client=("127.0.0.1", 12345)) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/vendas").status_code == 403
    with TestClient(app, base_url="http://127.0.0.1:8080", client=("10.0.0.5", 12345)) as c:
        assert c.get("/health").status_code == 403
