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
    @app.api_route("/{path:path}", methods=["GET","HEAD","POST","PUT","PATCH","DELETE"])
    def ver(path):
        from fastapi.responses import JSONResponse
        return JSONResponse({"rota": path}, headers={"Cache-Control":"private, max-age=3600"})
    return app


def test_http_bloqueio_antes_ativa_expira_ate_com_sessao():
    dados = {}
    agora = [INICIO]
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, modulos=frozenset({"mooduo_pos_retail"}),
                       ler=lambda: dados, agora=lambda: agora[0])
    with TestClient(app, base_url="https://" + HOST) as c:
        assert c.get("/produtos").status_code == 403
        dados.update(slug=SLUG, inicio=INICIO, expira=EXPIRA)
        assert c.get("/produtos").json() == {"rota": "produtos"}
        assert c.get("/api/relacao?model=core.produto").status_code == 200
        assert c.get("/api/pdv/produtos").status_code == 200
        assert c.get("/produtos", headers={"host": "outro.mooduo.com.br"}).status_code == 403
        for rota in ("/integracoes/mcp", "/modulos", "/api/v1", "/configuracoes", "/oauth/authorize", "/api/pdv/produtosfoo", "/.well-known/oauth-protected-resource"):
            assert c.get(rota).status_code == 403
        agora[0] = EXPIRA
        r = c.get("/produtos", cookies={"session": "sintetica"})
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
           "MOODUO_EMAIL_ENVIO_REAL": "0", "MOODUO_CLOUD_TRIAL_MODULES": "mooduo_pos_retail"}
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
        assert c.get("/produtos").status_code == 403
        with pytest.raises(WebSocketDisconnect) as exc:
            with c.websocket_connect("/ws"):
                pass
        assert exc.value.code == 1008


def test_health_e_restricao_loopback():
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, ler=lambda: {})
    with TestClient(app, base_url="http://127.0.0.1:8080", client=("127.0.0.1", 12345)) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/produtos").status_code == 403
    with TestClient(app, base_url="http://127.0.0.1:8080", client=("10.0.0.5", 12345)) as c:
        assert c.get("/health").status_code == 403


def test_politica_metodo_rotas_modulo_cache_e_rejeicoes():
    app = _app()
    app.add_middleware(TrialGuard, slug=SLUG, modulos=frozenset({"mooduo_pos_retail","mooduo_3d"}),
                       ler=lambda: {"slug":SLUG,"inicio":INICIO,"expira":EXPIRA}, agora=lambda: INICIO)
    uid = "12345678-1234-1234-1234-123456789012"
    with TestClient(app, base_url="https://" + HOST) as c:
        for verbo, rota in (
                ("GET","/"),("GET","/login"),("POST","/login"),("POST","/login/2fa/ativar"),
                ("GET","/teste/definir-senha"),("POST","/teste/definir-senha"),
                ("GET","/conta/seguranca"),("POST","/conta/tema"),("POST","/logout"),
                ("GET","/static/css/base.css"),("GET","/produtos"),
                ("GET","/api/relacao?model=core.produto&q=teste"),
                ("GET","/api/pdv/produtos"),("POST","/pdv/caixa"),
                ("POST",f"/pdv/caixa/{uid}/item"),("POST",f"/pdv/item/{uid}/quantidade"),
                ("GET","/3d/modelos"),("GET",f"/3d/editor/{uid}")):
            r = c.request(verbo,rota)
            assert r.status_code == 200, (verbo,rota)
            assert r.headers["cache-control"] == "no-store"
        for verbo, rota in (
                ("GET","/whatsapp/configuracoes"),("POST","/whatsapp/configuracoes"),
                ("GET","/fiscal?aba=habilitacao"),("POST","/fiscal/pendentes/transmitir"),
                ("GET","/dfe"),("POST","/dfe/buscar"),("POST","/sincronizacao/enviar"),
                ("GET","/email"),("GET","/studio"),("GET","/x/core.user"),
                ("POST","/api/relacao"),("GET","/api/relacao"),
                ("GET","/api/relacao?model=core.user"),("GET","/api/relacao?model=core.produto&model=core.user"),
                ("GET","/api/relacao?model=core.produto&source=core.user"),
                ("GET","/api/relacao?model=core.produto&limit=100"),("GET","/selecionar/core.user"),
                ("GET","/imagem/core.company/1/certificado"),("POST","/produtos"),
                ("POST",f"/pdv/caixa/{uid}/finalizar"),("POST","/pdv/api/sincronizar"),
                ("GET","/pdv/sw.js"),("GET","/pdv/offline"),("GET","/3d/admin/modelos"),
                ("POST","/3d/admin/pacote/importar"),("GET","/3d/modelos/novo"),
                ("GET","/restaurante/mapa"),("GET","/ponto"),("GET","/site"),
                ("POST","/conta/seguranca/desativar"),("PUT","/login"),("DELETE","/produtos"),
                ("GET","/produtos%2F"+uid),("GET","/produtos//"+uid),
                ("GET","/static/%2E%2E/configuracoes")):
            r = c.request(verbo,rota)
            assert r.status_code == 403, (verbo,rota)
            assert r.headers["cache-control"] == "no-store"
        assert c.get("/static/sw.js",headers={"Service-Worker":"script"}).status_code == 403
        assert c.get("/static/sw.js",headers={"Sec-Fetch-Dest":"serviceworker"}).status_code == 403


@pytest.mark.parametrize("modulo,rota",[
    ("mooduo_pos_retail","/pdv"),("mooduo_pos_restaurant","/restaurante/painel"),
    ("mooduo_service","/servicos"),("mooduo_petshop","/petshop/pets"),
    ("mooduo_website","/site/sites"),("mooduo_ecommerce","/site/ecommerce/produtos"),
    ("mooduo_entregas","/entregas"),("mooduo_locacao","/locacao/contratos"),
    ("mooduo_ponto","/ponto/registros"),("mooduo_3d","/3d/modelos"),
])
def test_modulo_selecionado_e_negado_quando_ausente(modulo,rota):
    for selecionado in (False,True):
        mods=frozenset({modulo}) if selecionado else frozenset()
        app = _app()
        app.add_middleware(TrialGuard, slug=SLUG, modulos=mods,
                           ler=lambda: {"slug":SLUG,"inicio":INICIO,"expira":EXPIRA}, agora=lambda: INICIO)
        with TestClient(app, base_url="https://" + HOST) as c:
            assert c.get(rota).status_code == (200 if selecionado else 403)


def test_modulos_config_exatos_sem_repeticao():
    from mooduo.web.trial_policy import parse_modulos
    assert parse_modulos("mooduo_3d,mooduo_locacao")==frozenset({"mooduo_3d","mooduo_locacao"})
    for valor in (None,"","mooduo_mcp","mooduo_3d,mooduo_3d"," mooduo_3d","mooduo_3d,"):
        with pytest.raises(ValueError):
            parse_modulos(valor)


def test_cookie_secure_trial_independente_do_modo_local(monkeypatch):
    from starlette.middleware.sessions import SessionMiddleware
    from mooduo.web.cookie_seguro import CookieSeguroMiddleware
    from fastapi.responses import PlainTextResponse
    from fastapi import Request

    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "nunca")
    app = FastAPI()

    @app.get("/produtos")
    def produtos(request: Request):
        request.session["uid"] = "sintetico"
        resposta = PlainTextResponse("ok")
        resposta.set_cookie("mooduo_csrf", "sintetico")
        resposta.set_cookie("outro", "1")
        return resposta

    app.add_middleware(SessionMiddleware, secret_key="somente-laboratorio")
    app.add_middleware(CookieSeguroMiddleware)
    app.add_middleware(TrialGuard, slug=SLUG, modulos=frozenset({"mooduo_pos_retail"}),
                       ler=lambda: {"slug": SLUG, "inicio": INICIO, "expira": EXPIRA},
                       agora=lambda: INICIO)
    with TestClient(app, base_url="https://" + HOST) as c:
        r = c.get("/produtos")
        assert r.status_code == 200
        cookies = r.headers.get_list("set-cookie")
        sessao = next(x for x in cookies if x.startswith("session="))
        csrf = next(x for x in cookies if x.startswith("mooduo_csrf="))
        outro = next(x for x in cookies if x.startswith("outro="))
        assert "; secure" in sessao.lower() and "; httponly" in sessao.lower()
        assert "; secure" in csrf.lower() and "; secure" not in outro.lower()
        assert r.headers["cache-control"] == "no-store"
