"""Catálogo em lista nativa, sem alterar a navegação do Kanban."""

from contextlib import nullcontext
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from mooduo.web import app as W
from mooduo.web import m3d_web as M


def test_lista_do_catalogo(monkeypatch):
    ctx = {"user": {"id": "teste"}}
    itens = [{"id": str(i), "nome": f"Modelo {i:02}", "categoria": "Peças" if i < 41 else "",
              "global": i == 41, "miniatura": False, "destaque": i == 0} for i in range(43)]
    monkeypatch.setattr(M, "load_context", lambda request: ctx)
    monkeypatch.setattr(M, "env_of", lambda _: nullcontext(SimpleNamespace(acesso=None)))
    monkeypatch.setattr(M.A3, "e_admin_empresa", lambda _: False)
    monkeypatch.setattr(M.C3, "modelos_visiveis", lambda env, q: [m for m in itens if q in m["nome"]])
    monkeypatch.setattr(M, "render", lambda req, name, ctx, **data: HTMLResponse(
        W.templates.env.get_template(name).render(request=req, ctx=None, **data)))
    app = FastAPI()
    app.include_router(M.router)
    with TestClient(app) as c:
        assert 'm3d-card' in c.get("/3d/modelos").text
        html = c.get("/3d/modelos?view=list").text
        assert html.count('data-href="/3d/editor/') == 40
        assert 'aria-sort="ascending"' in html
        assert 'm3d-ptable' not in html
        assert 'href="/3d/editor/0"' in html
        assert 'data-label="Nome"' in html
        assert 'aria-label="Próxima"' in html
        outra = c.get("/3d/modelos?view=list&offset=10000").text
        assert outra.count('data-href="/3d/editor/') == 3
        assert "Sem família" in outra
        ordem = c.get("/3d/modelos?view=list&ordem=nome&direcao=desc&origem=empresa&q=Modelo").text
        assert ordem.index('data-href="/3d/editor/42"') < ordem.index('data-href="/3d/editor/40"')
        assert 'data-href="/3d/editor/41"' not in ordem
        assert 'aria-sort="descending"' in ordem
        assert 'name="ordem" value="nome"' in ordem
        assert "Nada encontrado" in c.get("/3d/modelos?view=list&q=incorreto").text
        c.cookies.set("o_cel", "1")
        mobile = c.get("/3d/modelos?view=list&q=Modelo&origem=empresa")
        assert "m3d-card" in mobile.text and "m3d-mtable" not in mobile.text
        assert 'title="Lista"' not in mobile.text and 'title="Kanban"' in mobile.text
        assert 'data-href="/3d/editor/41"' not in mobile.text and 'href="/3d/editor/41"' not in mobile.text
        assert 'data-q="Modelo"' in mobile.text
        assert not any(k.startswith("m3d_modelos_visao_") for k in mobile.cookies)
        c.cookies.set("o_cel", "0")
        assert "m3d-mtable" in c.get("/3d/modelos").text
