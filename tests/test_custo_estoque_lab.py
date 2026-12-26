"""Livro de estoque sintético: autorização não interfere nos custos internos."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.custo_estoque_lab import VALORIZACAO
from mooduo.orm.politica_custo import VER_CUSTO
from mooduo.orm.safe_api import SafeRecords
from mooduo.orm.safe_eval import SandboxError


def test_lab_movimentos_custo_transacional_empresa_e_revogacao(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Estoque QA", "login": "lab.estoque.custo",
                                     "company_id": env.company_id,
                                     "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-lab-27"})
        ids = []
        for empresa, custo in ((companies["A"], "31.125"), (companies["B"], "92.375")):
            tag = "MOV-QA-" + uuid4().hex[:8]
            prod = env["core.produto"].create({"sku": tag, "nome": tag, "preco_base": 100,
                                               "company_id": empresa}).id
            ponto, mov = uuid4(), uuid4()
            env.conn.execute("INSERT INTO estoque_ponto(id,company_id,nome) VALUES (%s,%s,%s)",
                             (ponto, empresa, tag))
            env.conn.execute("""INSERT INTO estoque_movimento
                (id,company_id,ponto_id,produto_id,tipo,quantidade,origem,custo_unitario)
                VALUES (%s,%s,%s,%s,'entrada',2,'teste-custo',%s)""",
                             (mov, empresa, ponto, prod, Decimal(custo)))
            ids.append(mov)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        m = e["estoque.movimento"]
        dom = Filter.in_("id", ids)
        rs = m.search(dom)
        assert set(rs.ids) == set(ids)
        assert all(r["quantidade"] == 2 and "custo_unitario" not in r for r in rs.read())
        assert m.sum_of("quantidade", dom) == 4
        for grant in (None, VALORIZACAO, VER_CUSTO):
            if grant:
                env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                 (u.id, gids[grant]))
            if grant != VER_CUSTO:
                for chamada in (lambda: m.search(dom, order="custo_unitario desc"),
                                lambda: m.search_count(Filter.and_(dom, Filter.gt("custo_unitario", 0))),
                                lambda: m.sum_of("custo_unitario", dom)):
                    with pytest.raises(AccessError):
                        chamada()
                assert all("custo_unitario" not in r for r in rs.read())
            else:
                rows = {r["id"]: r for r in rs.read()}
                assert rows[ids[0]]["custo_unitario"] == Decimal("31.125")
                assert "custo_unitario" not in rows[ids[1]]
                assert m.sum_of("custo_unitario", dom) == Decimal("31.125")
                assert m.search(dom, order="custo_unitario desc").ids == [ids[0]]
                assert m.search_count(Filter.and_(dom, Filter.gt("custo_unitario", 0))) == 1
                with pytest.raises(SandboxError):
                    SafeRecords(m.browse(ids[0]), writable=False)._safe_get("custo_unitario")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, gids[VALORIZACAO]))
        assert all("custo_unitario" not in r for r in rs.read())
        with pytest.raises(AccessError):
            m.sum_of("custo_unitario", dom)
        assert m.browse(ids[0]).custo_unitario == Decimal("31.125")
        assert m.browse(ids[1]).custo_unitario == Decimal("92.375")
