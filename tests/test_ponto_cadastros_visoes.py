"""Pesquisa e indicadores dos cadastros de ponto sem depender de registros fictícios."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

import pytest
from fastapi import Request
from starlette.responses import RedirectResponse

@pytest.fixture
def cadastros(database):
    from mooduo.web import ponto_cadastros_web
    return ponto_cadastros_web


def _request():
    return Request({"type": "http", "query_string": b"q=equipe&f=injetado"})


@pytest.mark.parametrize(("cadastro", "modelo"), [("jornadas", "ponto.jornada"), ("vinculos", "ponto.vinculo")])
def test_painel_usa_mesmos_filtros_da_lista_e_do_kanban(monkeypatch, cadastros, cadastro, modelo):
    ctx = {"user": {"is_admin": True}}
    cfg = cadastros._RECORDS_CONFIG[modelo]
    esperados = dict(cadastros._PAINEL_CADASTROS[cadastro][1])
    chamadas = []
    env = {modelo: SimpleNamespace(search_count=lambda filtro: len(filtro))}
    monkeypatch.setattr(cadastros, "load_context", lambda _: ctx)
    monkeypatch.setattr(cadastros, "env_of", lambda _: nullcontext(env))

    def consulta(request, ambiente, mod, busca, filtros):
        assert request.query_params.get("f") is None
        assert ambiente is env and mod == modelo and busca == "Equipe & RH"
        chamadas.extend(filtros)
        return filtros, None

    monkeypatch.setattr(cadastros, "consulta_da_lista", consulta)
    monkeypatch.setattr(cadastros, "render", lambda request, nome, ctx, **kw: (nome, kw))
    nome, dados = cadastros.painel_cadastro(_request(), cadastro, "  Equipe & RH  ")
    assert nome == "ponto_cadastro_painel.html"
    assert cfg["painel_url"] == dados["rota"]
    assert chamadas == list(esperados.values())
    for item in dados["cards"]:
        assert item["valor"] == 1
        assert urlsplit(item["url"]).path == cfg["base"]
        assert parse_qs(urlsplit(item["url"]).query) == {
            "f": [esperados[item["titulo"]]], "q": ["Equipe & RH"], "view": ["list"]
        }
    assert parse_qs(urlsplit(dados["visoes"]["kanban"]).query)["view"] == ["kanban"]


def test_painel_bloqueia_usuario_nao_administrador_antes_de_consultar(monkeypatch, cadastros):
    bloqueado = RedirectResponse("/configuracoes", status_code=303)
    monkeypatch.setattr(cadastros, "load_context", lambda _: {"user": {"is_admin": False}})
    monkeypatch.setattr(cadastros, "_admin_block", lambda *_: bloqueado)

    def nao_consultar(_):
        pytest.fail("Usuário sem autorização não pode abrir o ambiente de dados do painel")

    monkeypatch.setattr(cadastros, "env_of", nao_consultar)
    assert cadastros.painel_cadastro(_request(), "vinculos") is bloqueado


def test_visoes_nativas_tem_busca_com_os_filtros_usados_pelos_cards(cadastros):
    caminho = Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_ponto/views/ponto_views.xml"
    root = ElementTree.parse(caminho).getroot()
    for modelo, filtros in cadastros._PAINEL_CADASTROS.values():
        assert cadastros._RECORDS_CONFIG[modelo]["kanban_no_celular"] is True
        views = {v.get("type"): v for v in root.findall(f"view[@model='{modelo}']")}
        assert {"list", "kanban", "form", "search"} <= views.keys()
        assert {filtro for _, filtro in filtros} <= {node.get("name") for node in views["search"].iter("filter")}
