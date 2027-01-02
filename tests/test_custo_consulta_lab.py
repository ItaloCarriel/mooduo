"""Consultas, API JSON e isolamento de custos do produto (PG sintético)."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.domain import Raw
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_consulta_leitura_preco_custo_margem_e_origem(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Consulta custo fictícia", "login": "lab.consulta.custo",
                                     "company_id": env.company_id, "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-lab-27"})
        m = env["core.produto"]
        a = m.create({"sku": "LAB-CONS-A", "nome": "Produto A", "preco_base": 30, "valor_compra": 20})
        b = m.create({"sku": "LAB-CONS-B", "nome": "Produto B", "preco_base": 80, "valor_compra": 40,
                      "company_id": companies["B"]})
        tag = Filter.in_("id", [a.id, b.id])
        # Snapshot econômico antes de ativar. Sem zerar ou modificar campo.
        assert a.valor_compra == 20 and a.custo_varejo == 20 and a.margem_varejo == 50
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        assert {VER_CUSTO, VER_MARGEM} <= set(gids)
        assert not {VER_CUSTO, VER_MARGEM} & set(O.grupos_do_lab(env.conn))
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        m = e["core.produto"]
        rs = m.search(tag)
        assert len(rs) == 2
        assert all("valor_compra" not in row and "margem_varejo" not in row for row in rs.read())
        assert {row["preco_base"] for row in rs.read()} == {30, 80}
        for f in (lambda: m.search(Filter.and_(tag, Filter.gt("valor_compra", 1))),
                  lambda: m.search_count(Filter.and_(tag, Filter.not_(Filter.gt("valor_compra", 30)))),
                  lambda: m.search(tag, order="valor_compra desc"),
                  lambda: m.sum_of("valor_compra", tag),
                  lambda: m.sum_of("preco_base", Filter.and_(tag, Filter.eq("valor_compra", 20))),
                  lambda: m.search(Filter.and_(tag, Raw("true")))):
            with pytest.raises(AccessError, match="permissão"):
                f()
        # Margem sem custo não revela a relação exata com preço.
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[VER_MARGEM]))
        assert all("margem_varejo" not in row for row in rs.read())
        with pytest.raises(AccessError):
            m.sum_of("margem_varejo", tag)
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[VER_CUSTO]))
        rows = {r["id"]: r for r in rs.read()}
        assert rows[a.id]["valor_compra"] == 20 and rows[a.id]["margem_varejo"] == 50
        assert "valor_compra" not in rows[b.id] and "margem_varejo" not in rows[b.id]
        assert m.search(Filter.and_(tag, Filter.gt("valor_compra", 0))).ids == [a.id]
        assert m.search_count(Filter.and_(tag, Filter.gt("valor_compra", 0))) == 1
        assert m.search(tag, order="valor_compra desc").ids == [a.id]
        assert m.sum_of("valor_compra", tag) == 20
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (u.id, gids[VER_CUSTO]))
        assert "valor_compra" not in rs.read()[0]  # mesmo recordset após revogação
        with pytest.raises(AccessError):
            m.sum_of("valor_compra", tag)
        # A projeção nunca muda o snapshot privado de cálculo.
        assert m.browse(a.id)._records[0]["valor_compra"] == Decimal("20")
        assert m.browse(a.id)._records[0]["custo_varejo"] == Decimal("20")


def test_lab_api_produtos_nao_serializa_custo_sem_grupo(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "LAB-API-" + uuid4().hex[:10]
    with env_commit(cid) as env:
        p = env["core.produto"].create({"nome": tag, "sku": tag, "preco_base": 30, "valor_compra": 20})
        pid = str(p.id)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)
    def linha():
        r = web_qa.get("/api/produtos")
        assert r.status_code == 200
        return next(row for row in r.json()["produtos"] if row["id"] == pid)
    assert "valor_compra" not in linha()
    assert "margem_varejo" not in linha()
    assert web_qa.get("/api/outbox?status=all").status_code == 403
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VER_CUSTO]))
    assert Decimal(linha()["valor_compra"]) == 20
    assert "margem_varejo" not in linha()
    with _admin() as adm:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
    assert "valor_compra" not in linha()
