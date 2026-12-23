from datetime import date
from uuid import uuid4

from starlette.requests import Request

from mooduo.web import busca_avancada as B
from mooduo.web.app import url_with
from mooduo.web import ponto_web as P  # noqa: E402 — rotas sob demanda carregam após o app


def _pedido(query=""):
    return Request({"type": "http", "method": "GET", "path": "/ponto/registros", "query_string": query.encode()})


def test_atalhos_filtros_e_links_do_ponto_estado():
    req = _pedido("visao=kanban&f=hoje&f=entrada&q=Ana&g=data&origem=web&pagina=3")
    visao, filtros, pagina = P._parametros(req, date(2026, 12, 17))
    assert (visao, filtros["inicio"], filtros["fim"], filtros["tipo"], pagina) == (
        "kanban", "2026-12-17", "2026-12-17", "entrada", 3)
    estado = P._estado_url(req, filtros)
    assert not ({"inicio", "fim", "tipo"} & estado.keys())
    assert "f=hoje&f=entrada" in P._url(estado, visao="lista")
    facetas = {item["label"]: item for item in P._facetas(estado, visao)}
    assert facetas["Data"]["kind"] == "group"
    assert "f=entrada" not in facetas["Entradas"]["remove"]
    assert "pagina=" not in facetas["Entradas"]["remove"]


def test_favorito_ponto_chave_e_sanitizacao():
    assert B.chave_favorito_ponto(uuid4()) != B.chave_favorito_ponto(uuid4())
    assert B.consulta_limpa("pagina=2&g=data&f=hoje&f=entrada&origem=web&company_id=outro",
                           B.PONTO_FAVORITO_PARAMS) == "g=data&f=hoje&f=entrada&origem=web"


def test_favorito_ponto_nunca_cruza_empresa_ou_titular(make_env):
    from .msg_helpers import usuario

    with make_env("A", allowed="AB") as a:
        uid = usuario(a, "fav.ponto.teste", a.company_id)
        outro = usuario(a, "fav.ponto.outro", a.company_id)
        chave_a = B.chave_favorito_ponto(a.company_id)
        rid = B.salvar_favorito(a, uid, chave_a, "Turno", "f=hoje&g=data", padrao=True, compartilhada=True)
        assert B.listar_favoritos(a, outro, chave_a) == []
        assert B.favorito_padrao(a, uid, chave_a) == "f=hoje&g=data"
        with make_env("B", allowed="AB") as b:
            chave_b = B.chave_favorito_ponto(b.company_id)
            assert B.listar_favoritos(b, uid, chave_b) == []
            assert not B.excluir_favorito(b, uid, rid)
        assert B.excluir_favorito(a, uid, rid)


def test_http_lista_entrega_searchview_nativa_com_painel_intacto(monkeypatch):
    from contextlib import nullcontext
    from datetime import datetime, timezone
    from pathlib import Path
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.responses import HTMLResponse
    from fastapi.testclient import TestClient
    from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape

    app = FastAPI()
    app.include_router(P.router)
    diretorio = Path(P.__file__).parent / "templates"
    template = Environment(loader=ChoiceLoader([
        DictLoader({"base.html": '{% import "_ui.html" as ui with context %}{% block content %}{% endblock %}'}),
        FileSystemLoader(diretorio),
    ]), autoescape=select_autoescape())
    template.globals["url_with"] = url_with
    template.filters["dt"] = str
    empresa, usuario, pessoa = uuid4(), uuid4(), uuid4()
    instante = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
    dados = (4, "Funcionário teste", instante, "entrada", "web", False, None, pessoa)

    class Banco:
        def execute(self, sql, args):
            if "SELECT count(*)" in sql:
                return SimpleNamespace(fetchone=lambda: (1,))
            assert empresa in args
            assert sql.count("%s") == len(args)
            return SimpleNamespace(fetchall=lambda: [dados])

    monkeypatch.setattr(P, "load_context", lambda _: {"user": {"id": usuario}, "company_id": empresa})
    monkeypatch.setattr(P, "env_of", lambda _: nullcontext(SimpleNamespace(company_id=empresa, conn=Banco())))
    monkeypatch.setattr(P.clock, "fuso", lambda env: timezone.utc)
    monkeypatch.setattr(P.clock, "now", lambda: instante)
    monkeypatch.setattr(P, "_vinculos_escopo", lambda *a: [])
    monkeypatch.setattr(P.busca, "listar_favoritos", lambda *a: [])
    monkeypatch.setattr(P, "_indicadores", lambda *a: ({}, {}))
    monkeypatch.setattr(P, "render", lambda request, nome, ctx, **data: HTMLResponse(
        template.get_template(nome).render(request=request, ctx=ctx, **data)))

    with TestClient(app) as cliente:
        for visao in ("lista", "kanban"):
            r = cliente.get(f"/ponto/registros?visao={visao}&f=entrada&g=data")
            assert r.status_code == 200
            assert "data-search-toggle" in r.text
            assert all(s in r.text for s in ("Agrupar por", "Favoritos", "Adicionar filtro personalizado"))
            assert "17/12/2026" in r.text
            assert "Remover Entradas" in r.text
        celular = cliente.get("/ponto/registros?visao=lista&f=entrada&g=data", headers={"cookie": "o_cel=1"})
        assert celular.status_code == 200
        assert 'aria-label="Marcações agrupadas"' in celular.text
        assert 'aria-label="Registros de ponto"' not in celular.text
        assert 'title="Lista"' not in celular.text
        assert "Remover Entradas" in celular.text and "17/12/2026" in celular.text
        painel = cliente.get("/ponto/registros?visao=painel")
        assert painel.status_code == 200
        assert "Filtros do painel" in painel.text and "data-search-toggle" not in painel.text
