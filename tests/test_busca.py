"""Busca das listas do Técnico/Studio: texto livre, filtros (OU no mesmo grupo, E entre grupos) e agrupar por."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


def test_visoes_tem_busca_com_filtros_e_agrupar_por(web):
    t = web.get("/studio/visoes").text
    assert 'data-searchview' in t and "Filtros" in t and "Agrupar por" in t
    assert "Formulário" in t and "Criadas no Studio" in t and "Herdam de outra" in t
    assert "o-list-group" not in t
    # texto livre
    t = web.get("/studio/visoes?q=clientes.grupo").text
    assert "mooduo_clientes.grupo_form" in t and "mooduo_core.produto_form" not in t
    # filtros do mesmo grupo se somam (OU)
    t = web.get("/studio/visoes?f=tipo_form&f=tipo_list&q=clientes.grupo").text
    assert "grupo_form" in t and "grupo_list" in t and "grupo_search" not in t
    # grupos diferentes se combinam (E)
    t = web.get("/studio/visoes?f=tipo_form&f=herda").text
    assert "mooduo_dfe.empresa_form" in t and "mooduo_clientes.grupo_form" not in t
    # agrupar por modelo: cabeçalhos de grupo recolhíveis e a etiqueta da busca
    t = web.get("/studio/visoes?g=modelo").text
    assert "o-list-group" in t and "o-count" in t and "o-facet-group" in t
    # filtro desconhecido é ignorado, não quebra
    assert web.get("/studio/visoes?f=nao-existe&g=nada").status_code == 200
    assert "Nenhuma visão encontrada" in web.get("/studio/visoes?q=zzzz-nada").text


def test_modelos_e_campos_do_tecnico_com_filtros_e_grupos(web):
    t = web.get("/configuracoes/tecnico/modelos").text
    assert "Agrupar por" in t and "Personalizado" in t and "Aceitam campos novos" in t
    t = web.get("/configuracoes/tecnico/modelos?g=modulo&q=core").text
    assert "o-list-group" in t and "core.produto" in t
    t = web.get("/configuracoes/tecnico/campos?f=obrigatorio&q=core.produto").text
    assert "core.produto" in t and "o-facet-filter" in t
    t = web.get("/configuracoes/tecnico/campos?g=modelo&q=core.parceiro").text
    assert "o-list-group" in t and "core.parceiro" in t


def test_listas_de_automacao_com_filtros_e_grupos(web):
    for pagina in ("/studio/acoes", "/studio/agendadas", "/studio/automacoes"):
        t = web.get(pagina).text
        assert "data-searchview" in t, pagina
        assert web.get(f"{pagina}?g=modelo&f=ativas").status_code == 200, pagina
    assert "Tipo de ação" in web.get("/studio/acoes").text and "Gatilho" in web.get("/studio/automacoes").text
    assert "Com erro na última" in web.get("/studio/agendadas").text
