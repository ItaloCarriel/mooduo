"""Fundação de sessão por empresa de avaliação; dados e atores fictícios."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from mooduo import trial_shared as T
from mooduo.orm import AccessError
from mooduo.web.trial_shared_guard import SharedTrialGuard, instalar


def _dados():
    u, c = uuid4(), uuid4()
    inicio = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return dict(usuario=u, marcado=True, grant=("ativo", c, ["mooduo_pos_retail"], inicio,
                  inicio + T.DURACAO), ativo=True, administrador=False, desenvolvedor=False,
                debug=False, empresa_padrao=c, empresas=[c], agora=inicio)


@pytest.mark.parametrize("alterar", [
    lambda d: {"marcado": False},
    lambda d: {"grant": None},
    lambda d: {"ativo": False},
    lambda d: {"administrador": True},
    lambda d: {"desenvolvedor": True},
    lambda d: {"debug": True},
    lambda d: {"empresa_padrao": uuid4()},
    lambda d: {"empresas": [d["empresa_padrao"], uuid4()]},
    lambda d: {"empresas": []},
    lambda d: {"agora": d["grant"][4]},
    lambda d: {"grant": ("revogado", *d["grant"][1:])},
    lambda d: {"grant": (*d["grant"][:2], ["mooduo_mcp"], *d["grant"][3:])},
    lambda d: {"grant": (*d["grant"][:2], ["mooduo_pos_retail"] * 2, *d["grant"][3:])},
])
def test_grant_inconsistente_falha_fechada(alterar):
    d = _dados()
    assert T.resolver(**d).empresa == d["empresa_padrao"]
    with pytest.raises(AccessError):
        T.resolver(**{**d, **alterar(d)})
    assert T.resolver(**{**d, "marcado": False, "grant": None, "administrador": True}) is None


def test_sessao_compartilhada_normal_expira_e_bloqueia_outras_empresas():
    a, b = _dados(), _dados()
    normal = _dados()
    normal.update(marcado=False, grant=None, administrador=True)
    identidades = {str(d["usuario"]): d for d in (a, b, normal)}
    app = FastAPI()

    @app.post("/login")
    def login(request: Request, usuario: str, empresa: str):
        request.session.update(uid=usuario, company_id=empresa)
        return {"ok": True}

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    def ver(request: Request, path: str):
        return JSONResponse({"uid": request.session.get("uid"), "rota": path}, headers={"cache-control": "private"})

    @app.websocket("/ws")
    async def socket(ws):
        await ws.accept()
        await ws.close()

    app.add_middleware(SharedTrialGuard, buscar=lambda uid: T.resolver(**identidades[uid]))
    app.add_middleware(SessionMiddleware, secret_key="isolado-ficticio", https_only=True)
    base = "https://homologacao.mooduo.com.br"
    with TestClient(app, base_url=base) as ca, TestClient(app, base_url=base) as cb, TestClient(app, base_url=base) as cn:
        for c, d in ((ca, a), (cb, b), (cn, normal)):
            assert c.post("/login", params={"usuario": str(d["usuario"]), "empresa": str(d["empresa_padrao"])}).status_code == 200
            assert c.get("/produtos").json()["uid"] == str(d["usuario"])
        assert ca.get("/produtos").headers["cache-control"] == "no-store"
        assert cb.get("/api/pdv/produtos").status_code == 200
        assert cn.get("/configuracoes").status_code == 200
        for p in ("/configuracoes", "/fiscal", "/integracoes/mcp", "/restaurante", "/pdv/sw.js"):
            assert ca.get(p).status_code == 403
        assert ca.post(f"/pdv/caixa/{uuid4()}/finalizar").status_code == 403
        assert ca.get("/produtos", headers={"host": "outro.mooduo.com.br"}).status_code == 403
        with pytest.raises(WebSocketDisconnect) as exc:
            with ca.websocket_connect("/ws"):
                pass
        assert exc.value.code == 1008
        a["agora"] = a["grant"][4]
        assert ca.get("/produtos").status_code == 403
        assert cb.get("/produtos").status_code == 200
        assert cn.get("/configuracoes").status_code == 200
    with TestClient(app, base_url=base) as c:
        assert c.post("/login", params={"usuario": str(b["usuario"]), "empresa": str(a["empresa_padrao"])}).status_code == 200
        assert c.get("/produtos").status_code == 403


def test_instalacao_inerte_e_banco_real_negado(monkeypatch):
    from types import SimpleNamespace

    app = FastAPI()
    monkeypatch.delenv(T.FLAG, raising=False)
    instalar(app)
    assert not app.user_middleware
    monkeypatch.setenv(T.FLAG, "1")
    conn = SimpleNamespace(execute=lambda _: SimpleNamespace(fetchone=lambda: ("mooduo_producao",)))
    with pytest.raises(AccessError, match="laboratório"):
        T.modo_lab(conn)
    for config in ("nunca", "auto"):
        monkeypatch.setenv("MOODUO_COOKIE_SECURE", config)
        with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
            instalar(app)
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "sempre")
    instalar(app)
    assert app.user_middleware[0].cls is SharedTrialGuard
