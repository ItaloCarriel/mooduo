from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.testclient import TestClient

from mooduo.web import app  # noqa: F401 — inicializa o app antes do router sob demanda
from mooduo.web import ponto_cadastros_web as P  # noqa: E402


def test_identificacao_cadastro_consulta_remocao_restritos(monkeypatch):
    app_teste = FastAPI()
    app_teste.include_router(P.router)
    uid, vinculo, pessoa = uuid4(), uuid4(), uuid4()
    ctx = {"user": {"id": uid, "is_admin": True}}
    dados = {}
    rec = SimpleNamespace(display_name="Vínculo fictício", _records=[{"parceiro_id": pessoa, "ativo": True}])
    monkeypatch.setattr(P, "load_context", lambda req: ctx)
    monkeypatch.setattr(P, "_admin_block", lambda req, ctx, cfg: None if ctx["user"]["is_admin"]
                        else RedirectResponse("/configuracoes", 303))
    monkeypatch.setattr(P, "env_of", lambda ctx: nullcontext({
        "ponto.vinculo": SimpleNamespace(browse=lambda ids: rec if ids == [vinculo] else None)}))
    monkeypatch.setattr(P, "render", lambda req, nome, ctx, **kw: HTMLResponse(str(kw["funcionario"])))
    monkeypatch.setattr(P.fotos, "tem", lambda env, rid: rid in dados)
    monkeypatch.setattr(P.fotos, "ler", lambda env, rid: dados.get(rid))
    monkeypatch.setattr(P.fotos, "guardar", lambda env, rid, bytes_, mime, esperado: dados.update({rid: bytes_})
                        if (esperado, mime) == (pessoa, "image/jpeg") else None)
    monkeypatch.setattr(P.fotos, "remover", lambda env, rid, esperado: dados.pop(rid) if esperado == pessoa else None)
    url = f"/ponto/cadastros/vinculos/{vinculo}/identificacao"
    with TestClient(app_teste, follow_redirects=False) as cliente:
        primeiro = cliente.get(url)
        assert primeiro.status_code == 200 and str(pessoa) in primeiro.text
        assert primeiro.headers["cache-control"] == "private, no-store"
        assert cliente.get(url + "/foto").status_code == 404
        envio = cliente.post(url, data={"funcionario": str(pessoa), "acao": "guardar"},
                            files={"foto": ("fake.jpg", b"foto sintetica", "image/jpeg")})
        assert envio.status_code == 303 and envio.headers["location"] == url
        imagem = cliente.get(url + "/foto")
        assert imagem.content == b"foto sintetica" and imagem.headers["cache-control"] == "private, no-store"
        ctx["user"]["is_admin"] = False
        assert cliente.get(url + "/foto").headers["location"] == "/configuracoes"
        assert cliente.post(url, data={"funcionario": str(pessoa), "acao": "remover"}).status_code == 303
        assert vinculo in dados
        ctx["user"]["is_admin"] = True
        assert cliente.post(url, data={"funcionario": str(pessoa), "acao": "remover"}).status_code == 303
        assert cliente.get(url + "/foto").status_code == 404
