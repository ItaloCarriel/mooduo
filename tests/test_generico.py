"""Cadastros Genérico (linha, sublinha, marca, fabricante) e o preenchimento padrão do produto."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_catalogo import generico as G
from mooduo.orm import Filter
from mooduo.seed import cnpj_com_dv


def _ids(env):
    G.garantir_genericos(env)
    return {modelo: G.id_generico(env, modelo) for modelo in (
        "catalogo.fabricante", "catalogo.marca", "catalogo.linha", "catalogo.sublinha")}


def test_migracao_cria_cadastros_compartilhados(make_env):
    with make_env("A") as env:
        ids = _ids(env)
        assert all(ids.values())
        fab = env["catalogo.fabricante"].browse([ids["catalogo.fabricante"]])
        marca = env["catalogo.marca"].browse([ids["catalogo.marca"]])
        lin = env["catalogo.linha"].browse([ids["catalogo.linha"]])
        sub = env["catalogo.sublinha"].browse([ids["catalogo.sublinha"]])
        assert fab.nome == "Genérico" and fab.company_id is None and fab.shared
        assert marca.nome == "Genérico" and marca.company_id is None and marca.fabricante_id == fab.id
        assert lin.nome == "Genérico" and lin.company_id is None
        assert sub.nome == "Genérico" and sub.company_id is None and sub.linha_id == lin.id


def test_garantir_e_idempotente(make_env):
    with make_env("A") as env:
        a = G.garantir_genericos(env)
        b = G.garantir_genericos(env)
        assert a == b
        n = env["catalogo.linha"].search_count(Filter.and_(
            Filter.is_null("company_id"), Filter.in_("nome", list(G.NOMES))))
        assert n == 1


def test_produto_novo_recebe_generico(make_env):
    with make_env("A") as env:
        ids = _ids(env)
        p = env["core.produto"].create({"sku": "GEN-P1", "nome": "Produto genérico QA"})
        assert p.fabricante_id == ids["catalogo.fabricante"]
        assert p.marca_id == ids["catalogo.marca"]
        assert p.linha_id == ids["catalogo.linha"]
        assert p.sublinha_id == ids["catalogo.sublinha"]


def test_produto_pode_trocar_o_valor(make_env):
    with make_env("A") as env:
        ids = _ids(env)
        outra = env["catalogo.linha"].create({"nome": "Linha própria QA", "shared": True})
        sub = env["catalogo.sublinha"].create({"nome": "Sublinha própria QA", "shared": True, "linha_id": outra.id})
        p = env["core.produto"].create({
            "sku": "GEN-P2", "nome": "Com linha própria",
            "linha_id": outra.id, "sublinha_id": sub.id,
        })
        assert p.linha_id == outra.id and p.sublinha_id == sub.id
        assert p.marca_id == ids["catalogo.marca"]
        p.write({"linha_id": ids["catalogo.linha"], "sublinha_id": ids["catalogo.sublinha"]})
        p = env["core.produto"].browse([p.id])
        assert p.linha_id == ids["catalogo.linha"] and p.sublinha_id == ids["catalogo.sublinha"]


def test_sublinha_so_preenche_se_linha_for_generico_ou_vazia(make_env):
    with make_env("A") as env:
        ids = _ids(env)
        outra = env["catalogo.linha"].create({"nome": "Outra linha QA", "shared": True})
        p = env["core.produto"].create({"sku": "GEN-P3", "nome": "Linha outra", "linha_id": outra.id})
        assert p.linha_id == outra.id
        assert p.sublinha_id is None
        p2 = env["core.produto"].create({"sku": "GEN-P4", "nome": "Linha genérica explícita",
                                         "linha_id": ids["catalogo.linha"]})
        assert p2.sublinha_id == ids["catalogo.sublinha"]


def test_create_com_campos_explicitamente_vazios(make_env):
    with make_env("A") as env:
        ids = _ids(env)
        p = env["core.produto"].create({
            "sku": "GEN-NONE", "nome": "Vazios explícitos QA",
            "fabricante_id": None, "marca_id": None, "linha_id": None, "sublinha_id": None,
        })
        assert p.fabricante_id == ids["catalogo.fabricante"]
        assert p.marca_id == ids["catalogo.marca"]
        assert p.linha_id == ids["catalogo.linha"]
        assert p.sublinha_id == ids["catalogo.sublinha"]


def test_importacao_vazia_recebe_generico(make_env):
    import mooduo.web.app  # noqa: F401 — quebra o import circular records/app
    from mooduo.web.io_dados import importar_linhas

    with make_env("A") as env:
        ids = _ids(env)
        r = importar_linhas(env, "core.produto",
                            ["nome", "sku", "ncm_id", "fabricante_id", "marca_id", "linha_id", "sublinha_id"],
                            [["Importado vazio QA", "GEN-IMP1", "09012100", "", "", "", ""]],
                            ["nome", "sku", "ncm_id", "fabricante_id", "marca_id", "linha_id", "sublinha_id"])
        assert r["criados"] == 1 and not r["erros"], r
        p = env["core.produto"].search(Filter.eq("sku", "GEN-IMP1"), limit=1)
        assert p.fabricante_id == ids["catalogo.fabricante"]
        assert p.marca_id == ids["catalogo.marca"]
        assert p.linha_id == ids["catalogo.linha"]
        assert p.sublinha_id == ids["catalogo.sublinha"]


def test_importacao_com_marca_preserva(make_env):
    import mooduo.web.app  # noqa: F401
    from mooduo.web.io_dados import importar_linhas

    with make_env("A") as env:
        ids = _ids(env)
        marca = env["catalogo.marca"].create({"nome": "Marca importada QA", "shared": True})
        r = importar_linhas(env, "core.produto",
                            ["nome", "sku", "ncm_id", "marca_id"],
                            [["Importado com marca QA", "GEN-IMP2", "09012100", "Marca importada QA"]],
                            ["nome", "sku", "ncm_id", "marca_id"])
        assert r["criados"] == 1 and not r["erros"], r
        p = env["core.produto"].search(Filter.eq("sku", "GEN-IMP2"), limit=1)
        assert p.marca_id == marca.id
        assert p.fabricante_id == ids["catalogo.fabricante"]
        assert p.linha_id == ids["catalogo.linha"]


def test_sql_preenche_so_campo_vazio(make_env, conn):
    sql = Path("mooduo/addons/mooduo_catalogo/migrations/0022_generico.sql").read_text(encoding="utf-8")
    with make_env("A") as env:
        ids = _ids(env)
        p = env["core.produto"].create({"sku": "GEN-P5", "nome": "Para preencher de novo"})
        env.conn.execute("UPDATE core_produto SET marca_id = NULL WHERE id = %s", (p.id,))
        env.conn.execute(sql)
        p = env["core.produto"].browse([p.id])
        assert p.marca_id == ids["catalogo.marca"]
        assert p.linha_id == ids["catalogo.linha"]
        outra = env["catalogo.marca"].create({"nome": "Marca já preenchida QA", "shared": True})
        p.write({"marca_id": outra.id})
        env.conn.execute("UPDATE core_produto SET fabricante_id = NULL WHERE id = %s", (p.id,))
        env.conn.execute(sql)
        p = env["core.produto"].browse([p.id])
        assert p.marca_id == outra.id
        assert p.fabricante_id == ids["catalogo.fabricante"]


def test_nova_empresa_enxerga_e_usa_o_compartilhado(make_env):
    from mooduo import db
    from mooduo.orm import Environment

    with make_env("A", allowed="ABC") as env:
        ids = _ids(env)
        nova = env["core.company"].create({
            "razao_social": "Empresa Genérico QA Ltda",
            "cnpj": cnpj_com_dv("776655440001"),
            "uf": "RO", "municipio_ibge": "1100205",
            "segmento": "varejo", "regime_tributario": "simples",
        })
        node_id, tag = db.node_identity(env.conn)
        env2 = Environment(
            env.conn, user_id=env.user_id, company_id=nova.id,
            company_ids=list(env.company_ids) + [nova.id],
            node_id=node_id, node_tag=tag)
        env2.apply_db_context()
        p = env2["core.produto"].create({"sku": "GEN-P6", "nome": "Produto da empresa nova"})
        assert p.company_id == nova.id
        assert p.linha_id == ids["catalogo.linha"]
        assert env2["catalogo.linha"].browse([p.linha_id]).company_id is None
        assert p.sublinha_id == ids["catalogo.sublinha"]
        assert p.marca_id == ids["catalogo.marca"]
        assert p.fabricante_id == ids["catalogo.fabricante"]


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_formulario_novo_ja_traz_generico(web, make_env):
    with make_env("A") as env:
        ids = _ids(env)
        fab, marca, lin, sub = (str(ids["catalogo.fabricante"]), str(ids["catalogo.marca"]),
                                str(ids["catalogo.linha"]), str(ids["catalogo.sublinha"]))
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    page = web.get("/produtos/novo").text
    assert page.count("Genérico") >= 4
    assert f'name="fabricante_id"' in page and fab in page
    assert f'name="marca_id"' in page and marca in page
    assert f'name="linha_id"' in page and lin in page
    assert f'name="sublinha_id"' in page and sub in page
    r = web.post("/produtos", data={"nome": "Pela tela Genérico", "sku": "GEN-TELA"})
    assert "salvo" in r.text
    with make_env("A") as env:
        p = env["core.produto"].search(Filter.eq("sku", "GEN-TELA"), limit=1)
        assert p
        assert p.fabricante_id == ids["catalogo.fabricante"]
        assert p.marca_id == ids["catalogo.marca"]
        assert p.linha_id == ids["catalogo.linha"]
        assert p.sublinha_id == ids["catalogo.sublinha"]
