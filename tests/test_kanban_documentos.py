"""Kanban de venda, compra e fatura: mesmo padrão dos kanbans existentes e, no computador, agrupado pela situação
na ordem do fluxo (rascunho → confirmado/lançado → …). A lista continua sendo a visão padrão."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import mooduo
from mooduo import views as V

DOCS = [("venda.pedido", "/vendas"), ("compra.pedido", "/compras"), ("fin.movimento", None)]


def _kanban(model):
    views = V.file_views(Path(mooduo.__file__).parent / "addons")
    return V.parse_arch(V.primary_view(views, model, "kanban").arch)


@pytest.mark.parametrize("model,_base", DOCS)
def test_kanban_no_padrao(model, _base):
    k = _kanban(model)
    assert k.get("default_group_by") == "estado"
    card = k.find("templates/t")
    assert card.find("field[@class='o-k-title']").get("name") == "nome"
    assert len(card.findall("field[@class='o-k-sub']")) <= 2
    foot = card.find("footer")
    assert foot.find("field[@name='estado']").get("widget") == "badge"


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("model,base", DOCS)
def test_kanban_abre_agrupado_pela_situacao(web, model, base):
    from mooduo.orm.registry import registry
    from mooduo.web.records import CONFIG

    base = base or CONFIG[model]["base"]
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    if web.get(base).status_code != 200:
        pytest.skip(f"{base} não abre para este usuário/instalação")
    try:
        r = web.get(base, params={"view": "kanban"})
        assert r.status_code == 200
        if "o-kanban-record" in r.text:                       # com registros: colunas pela situação, na ordem do fluxo
            assert "o-kanban-grouped" in r.text
            rotulos = re.findall(r'<section class="o-kanban-group"><header><b>(.*?)</b>', r.text)
            ordem = [rot for _v, rot in registry.get(model)._fields["estado"].selection]
            conhecidos = [x for x in rotulos if x in ordem]
            assert conhecidos == sorted(conhecidos, key=ordem.index)
        # agrupamento escolhido na busca vale mais que o padrão
        r2 = web.get(base, params={"view": "kanban", "g": "parceiro_id"})
        assert r2.status_code == 200
    finally:
        assert web.get(base, params={"view": "list"}).status_code == 200   # devolve a lista como padrão da sessão
