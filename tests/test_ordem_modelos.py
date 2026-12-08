"""Ordenação padrão das listas por modelo (Configurações › Técnico › Modelos)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_studio import models as S
from mooduo.addons.mooduo_studio import tecnico as T
from mooduo.orm import AccessError, Environment, registry


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)


def _bruno(env):
    uid = env.conn.execute("SELECT id FROM core_user WHERE login='bruno'").fetchone()[0]
    return Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                       node_id=env.node_id, node_tag=env.node_tag)


def _modelo_com_registros(env):
    m = S.create_module(env, name="mooduo_x_ordem", display_name="Ordem teste", depends=["mooduo_core"])
    S.create_model(env, module=m, label="Veículo")
    for nome in ("Beta", "Alfa", "Gama"):                       # criados nesta ordem: Beta, Alfa, Gama
        env["x_veiculo"].create({"x_name": nome})


def _nomes(env):
    return [r.x_name for r in env["x_veiculo"].search(limit=10)]


def test_opcoes_de_ordenacao_comecam_por_data_e_id_e_nao_oferecem_relacoes():
    opcoes = T.order_options(registry.get("core.produto"))
    nomes = [n for n, _r in opcoes]
    assert nomes[:3] == ["local_created_at", "local_updated_at", "id"]
    assert dict(opcoes)["local_created_at"] == "Data de criação" and dict(opcoes)["id"] == "ID (ordem de criação)"
    assert "nome" in nomes
    cls = registry.get("core.produto")
    assert not any(cls._fields[n].ttype in ("many2one", "one2many", "many2many", "binary", "json") for n in nomes)
    assert T.order_parts("nome, local_created_at desc") == [("nome", "asc"), ("local_created_at", "desc")]


def test_ordem_salva_vale_na_busca_e_restaurar_volta_ao_codigo(make_env):
    with make_env("A") as env:
        _modelo_com_registros(env)
        assert _nomes(env) == ["Alfa", "Beta", "Gama"]                                   # padrão do código: x_name
        assert T.set_model_order(env, "x_veiculo", [("x_name", "desc")]) == "x_name desc"
        assert _nomes(env) == ["Gama", "Beta", "Alfa"]
        item = {m["model"]: m for m in T.all_models(env.conn)}["x_veiculo"]
        assert item["order"] == "x_name desc" and item["order_custom"] and item["order_base"] == "x_name"
        # mais recentes primeiro: ID decrescente (uuid7 acompanha a criação) – Gama foi o último criado
        T.set_model_order(env, "x_veiculo", [("id", "desc")])
        assert _nomes(env) == ["Gama", "Alfa", "Beta"]
        T.set_model_order(env, "x_veiculo", [("id", "asc")])
        assert _nomes(env) == ["Beta", "Alfa", "Gama"]
        # duas chaves
        assert T.set_model_order(env, "x_veiculo", [("x_name", "desc"), ("id", "asc")]) == "x_name desc, id"
        # voltar ao padrão do código: sem linha guardada
        assert T.set_model_order(env, "x_veiculo", None) == "x_name"
        assert _nomes(env) == ["Alfa", "Beta", "Gama"]
        assert not env.conn.execute("SELECT 1 FROM studio_model_order").fetchone()
        # escolher a mesma ordem do código também não guarda nada
        T.set_model_order(env, "x_veiculo", [("x_name", "asc")])
        assert not env.conn.execute("SELECT 1 FROM studio_model_order").fetchone()
    assert registry.get("core.produto")._order == "nome" or registry.get("core.produto")._order


def test_modelo_de_base_usa_data_de_criacao_e_volta_ao_codigo(make_env):
    with make_env("A") as env:
        antes = registry.get("core.produto")._order
        T.set_model_order(env, "core.produto", [("local_created_at", "desc")])
        assert registry.get("core.produto")._order == "local_created_at desc"
        T.set_model_order(env, "core.produto", None)
        assert registry.get("core.produto")._order == antes
    assert registry.get("core.produto")._order == antes


def test_validacoes_e_so_administrador(make_env):
    with make_env("A") as env:
        _modelo_com_registros(env)
        with pytest.raises(S.StudioError, match="escolha um campo"):
            T.set_model_order(env, "x_veiculo", [("nao_existe", "asc")])
        with pytest.raises(S.StudioError, match="Escolha o campo"):
            T.set_model_order(env, "x_veiculo", [("", "asc")])
        with pytest.raises(S.StudioError, match="uma vez só"):
            T.set_model_order(env, "x_veiculo", [("x_name", "asc"), ("x_name", "desc")])
        with pytest.raises(S.StudioError, match="no máximo duas"):
            T.set_model_order(env, "x_veiculo", [("x_name", "asc"), ("id", "asc"), ("local_created_at", "asc")])
        with pytest.raises(S.StudioError, match="não encontrado"):
            T.set_model_order(env, "modelo.que.nao.existe", [("id", "asc")])
        with pytest.raises(AccessError):
            T.set_model_order(_bruno(env), "x_veiculo", [("x_name", "desc")])
        # campo que sumiu depois: a ordem do código continua valendo (não quebra a lista)
        env.conn.execute("INSERT INTO studio_model_order (model, ordem) VALUES ('core.produto', 'campo_que_sumiu')")
        S.load(env.conn)
        assert registry.get("core.produto")._order != "campo_que_sumiu"


def test_tela_do_modelo_define_e_restaura_a_ordem(conn):
    from mooduo.web.app import app

    try:
        with TestClient(app) as web:
            web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            base = "/configuracoes/tecnico/modelos/core.produto"
            page = web.get(base).text
            assert "Ordenação padrão das listas" in page and 'name="campo1"' in page and "Mais recentes primeiro" in page
            assert "Restaurar o padrão do código" not in page
            r = web.post(base + "/ordem", data={"campo1": "local_created_at", "dir1": "desc", "campo2": "", "dir2": "asc"})
            assert "Ordenação das listas: local_created_at desc" in r.text
            page = web.get(base).text
            assert "ajustada" in page and "Restaurar o padrão do código" in page
            assert 'value="desc" selected' in page
            r = web.post(base + "/ordem", data={"atalho": "recentes"})
            assert "local_created_at desc" in r.text
            r = web.post(base + "/ordem", data={"campo1": "nao_existe", "dir1": "asc"})
            assert "escolha um campo da lista" in r.text
            r = web.post(base + "/ordem", data={"restaurar": "1"})
            assert "restaurada" in r.text
            assert "Restaurar o padrão do código" not in web.get(base).text
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM studio_model_order")
            S._bump(conn)
