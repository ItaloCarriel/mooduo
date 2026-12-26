"""Autorização de entrada explícita de produto; banco e atores sintéticos."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_escrita_custo_origem_revogacao_e_calculo_nativo(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Escrita custo fictícia", "login": "lab.escrita.custo",
                                    "company_id": env.company_id, "company_ids": [companies["A"], companies["B"]],
                                    "nova_senha": "descartavel-lab-28"})
        p = env["core.produto"]
        a = p.create({"sku": "LAB-WRITE-A", "nome": "Produto A", "preco_base": 30, "valor_compra": 20})
        b = p.create({"sku": "LAB-WRITE-B", "nome": "Produto B", "preco_base": 80, "valor_compra": 40,
                      "company_id": companies["B"]})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        assert {ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM} <= set(gids)
        assert not set(gids) & set(O.grupos_do_lab(env.conn))
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        m = e["core.produto"]
        stale = m.browse(a.id)
        for vals in ({"valor_compra": 25}, {"frete_percentual": 10}, {"margem_varejo": 70},
                     {"custo_varejo": 5}, {"company_id": companies["B"]}, {"company_id": None}):
            with pytest.raises(AccessError):
                stale.write(vals)
        with pytest.raises(AccessError):
            m.browse([a.id, b.id]).write({"preco_base": 999})
        assert m.browse(a.id).preco_base == 30 and m.browse(b.id).preco_base == 80
        with pytest.raises(AccessError):
            m.create_batch([{"nome": "Válido", "sku": "LAB-WRITE-NEW", "preco_base": 10},
                            {"nome": "Sem direito", "sku": "LAB-WRITE-COST", "valor_compra": 10}])
        assert not m.search(Filter.eq("sku", "LAB-WRITE-NEW"))
        with pytest.raises(AccessError):
            m.create({"nome": "Global", "sku": "LAB-WRITE-GLOBAL", "shared": True})
        with pytest.raises(AccessError):
            m.create({"nome": "Outra", "sku": "LAB-WRITE-OUTRA", "company_id": companies["B"]})

        # Editar preço comum não implica pedir autorização para margem derivada.
        m.browse(a.id).write({"preco_base": 40})
        assert m.browse(a.id)._records[0]["margem_varejo"] == 100
        assert "margem_varejo" not in m.browse(a.id).read()[0]
        def grant(codigo):
            env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)",
                             (u.id, gids[codigo]))
        grant(ALTERAR_CUSTO)
        m.browse(a.id).write({"valor_compra": 25})
        produto = m.browse(a.id)
        assert produto._records[0]["valor_compra"] == Decimal("25")
        assert produto._records[0]["margem_varejo"] == Decimal("60")
        assert "valor_compra" not in produto.read()[0]
        # O snapshot que tinha custo 20 precisa ser relido antes da fórmula.
        stale.write({"preco_base": 50})
        assert m.browse(a.id)._records[0]["margem_varejo"] == 100
        with pytest.raises(AccessError):
            m.browse(b.id).write({"valor_compra": 999})
        with pytest.raises(AccessError):
            stale.write({"margem_varejo": 30})
        grant(VER_CUSTO)
        with pytest.raises(AccessError):
            stale.write({"margem_varejo": 30})
        grant(VER_MARGEM)
        stale.write({"margem_varejo": 30})
        assert m.browse(a.id).preco_base == Decimal("32.50")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, gids[ALTERAR_CUSTO]))
        assert stale.read()[0]["valor_compra"] == 25
        with pytest.raises(AccessError):
            stale.write({"valor_compra": 10})
        assert m.browse(a.id)._records[0]["valor_compra"] == 25


def test_lab_api_produtos_lote_atomico_escrever_sem_ler(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    prefixo = "LAB-WR-" + uuid4().hex[:9]
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)
    corpo = [{"sku": prefixo + "-A", "nome": "Sem custo", "preco_base": 30},
             {"sku": prefixo + "-B", "nome": "Com custo", "preco_base": 30, "valor_compra": 20}]
    r = web_qa.post("/api/produtos", json=corpo)
    assert r.status_code == 422 and "permissão" in r.json()["detail"]
    assert not any(p["sku"].startswith(prefixo) for p in web_qa.get("/api/produtos").json()["produtos"])
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (uid, gids[ALTERAR_CUSTO]))
    try:
        r = web_qa.post("/api/produtos", json=corpo)
        assert r.status_code == 201
        assert all("valor_compra" not in row and "margem_varejo" not in row for row in r.json()["criados"])
        with env_commit(cid) as env:
            p = env["core.produto"].search(Filter.eq("sku", prefixo + "-B"))
            assert p._records[0]["valor_compra"] == 20 and p._records[0]["margem_varejo"] == 50
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[ALTERAR_CUSTO]))
