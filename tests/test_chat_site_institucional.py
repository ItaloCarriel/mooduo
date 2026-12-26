from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mooduo.site_publico import app as public
from mooduo.site_publico import chat_store as store
from mooduo.web import chat_web

ORIGEM = "https://teste.mooduo.example"


@pytest.fixture
def canais(tmp_path, monkeypatch):
    empresa, usuario = uuid4(), uuid4()
    monkeypatch.setenv("MOODUO_CHAT_SITE_EMPRESA", str(empresa))
    monkeypatch.setenv("MOODUO_CHAT_SITE_OPERADOR", str(usuario))
    monkeypatch.setenv("MOODUO_CHAT_SITE_DIR", str(tmp_path / "chat"))
    monkeypatch.setenv("MOODUO_SITE_URL_PUBLICA", ORIGEM)
    raiz = tmp_path / "site"
    pasta = raiz / "1"
    pasta.mkdir(parents=True)
    (raiz / "atual").write_text("1")
    (pasta / "index.html").write_text("<html><head></head><body>Site</body></html>")
    (pasta / "privacidade.html").write_text("Aviso")
    monkeypatch.setattr(public, "RAIZ", raiz)
    env = SimpleNamespace(company_id=empresa, user_id=usuario, portal=False)
    monkeypatch.setattr(chat_web, "_ch", lambda: SimpleNamespace(
        chat_ligado=lambda _: True, eh_portal=lambda atual: atual.portal,
    ))

    @contextmanager
    def env_of(_):
        yield env

    monkeypatch.setattr(chat_web, "_web", lambda: (env_of, str, lambda _: {}, None, lambda *_: None))
    interno = FastAPI()
    interno.include_router(chat_web.router)
    with TestClient(public.app, base_url=ORIGEM) as visitor, TestClient(interno) as equipe:
        yield visitor, equipe, env


def enviar(visitor, texto, chave=None, origem=ORIGEM):
    return visitor.post("/atendimento/conversa", headers={"Origin": origem},
                        json={"mensagem": texto, "chave": chave or str(uuid4())})


def test_primeira_mensagem_abre_chat_e_resposta_volta(canais):
    visitor, equipe, _ = canais
    assert "Conversar agora" in visitor.get("/").text
    inicio = visitor.get("/atendimento/conversa")
    assert inicio.json() == {"itens": []}
    assert "HttpOnly" in inicio.headers["Set-Cookie"]
    assert "Secure" in inicio.headers["Set-Cookie"]
    assert equipe.get("/chat/site/caixa").json() == {"conversas": []}
    chave = str(uuid4())
    assert enviar(visitor, "Quero saber sobre vendas", chave).status_code == 200
    assert enviar(visitor, "Quero saber sobre vendas", chave).status_code == 200
    conversa, = equipe.get("/chat/site/caixa").json()["conversas"]
    assert conversa["nao_lidas"] == 1
    assert conversa["previa"] == "Quero saber sobre vendas"
    url = f'/chat/site/{conversa["id"]}/mensagens'
    assert len(equipe.get(url).json()["itens"]) == 1
    assert equipe.get("/chat/site/caixa").json()["conversas"][0]["nao_lidas"] == 0
    chave_envio = str(uuid4())
    for _ in range(2):
        assert equipe.post(url, data={"corpo": "Posso ajudar com isso!", "chave": chave_envio},
                           follow_redirects=False).status_code == 303
    retorno = visitor.get("/atendimento/conversa")
    assert "no-store" in retorno.headers["Cache-Control"]
    assert [(m["lado"], m["corpo"]) for m in retorno.json()["itens"]] == [
        ("visitante", "Quero saber sobre vendas"), ("equipe", "Posso ajudar com isso!"),
    ]


def test_isolamento_de_visitante_operador_empresa_e_portal(canais):
    visitor, equipe, env = canais
    assert enviar(visitor, "sem sessão").status_code == 403
    visitor.get("/atendimento/conversa")
    assert enviar(visitor, "outra origem", origem="https://outro.example").status_code == 403
    assert enviar(visitor, "conversa privada").status_code == 200
    cid = equipe.get("/chat/site/caixa").json()["conversas"][0]["id"]
    with TestClient(public.app, base_url=ORIGEM) as outro:
        assert outro.get(f"/atendimento/conversa?conversa={cid}").json() == {"itens": []}
    url = f"/chat/site/{cid}/mensagens"
    correto = env.user_id
    env.user_id = uuid4()
    assert equipe.get("/chat/site/caixa").status_code == 404
    assert equipe.get(url).status_code == 404
    assert equipe.post(url, data={"corpo": "sem permissão", "chave": str(uuid4())}).status_code == 404
    env.user_id = correto
    env.portal = True
    assert equipe.get(url).status_code == 404
    env.portal = False
    env.company_id = uuid4()
    assert equipe.get(url).status_code == 404


def test_limites_e_desativacao(canais, monkeypatch):
    visitor, _, _ = canais
    visitor.get("/atendimento/conversa")
    assert enviar(visitor, " ").status_code == 422
    assert enviar(visitor, "a" * 1001).status_code == 422
    assert enviar(visitor, "b" * 10000).status_code == 413
    for i in range(10):
        assert enviar(visitor, f"mensagem {i}").status_code == 200
    assert enviar(visitor, "limite").status_code == 429
    monkeypatch.delenv("MOODUO_CHAT_SITE_DIR")
    assert "Conversar agora" not in visitor.get("/").text
    assert visitor.get("/atendimento/conversa").status_code == 404


def test_sessao_expirada_nao_reabre_historico(canais, monkeypatch):
    visitor, equipe, _ = canais
    agora = store.time.time()
    visitor.get("/atendimento/conversa")
    assert enviar(visitor, "antiga").status_code == 200
    cid = equipe.get("/chat/site/caixa").json()["conversas"][0]["id"]
    monkeypatch.setattr(store.time, "time", lambda: agora + store.REABRIR + 2)
    assert visitor.get("/atendimento/conversa").json() == {"itens": []}
    assert equipe.get(f"/chat/site/{cid}/mensagens").json()["aberta"] is False
    assert enviar(visitor, "nova").status_code == 200
    assert [m["corpo"] for m in visitor.get("/atendimento/conversa").json()["itens"]] == ["nova"]
