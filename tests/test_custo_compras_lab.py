"""Consulta de documentos de compra no lab: atores e valores sintéticos."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO
from mooduo.orm.safe_api import SafeRecords
from mooduo.orm.safe_eval import SandboxError


def test_lab_compras_leitura_economica_empresa_revogacao(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Compras QA", "login": "lab.compras." + uuid4().hex[:10],
                                     "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-compras-lab"})
        # Vínculos de A/B e fonte exclusivamente sintética. Sem confirmação de pedido.
        ids, itens = [], []
        for cid, preco in ((companies["A"], "432.15"), (companies["B"], "987.65")):
            e_cid = env.with_company(cid)
            p = e_cid["compra.pedido"].create({"ref": "QA-" + uuid4().hex[:10], "company_id": cid,
                "item_ids": [("create", {"descricao": "Fictício", "quantidade": 2,
                                         "preco_unitario": Decimal(preco), "company_id": cid})]})
            ids.append(p.id)
            itens.append(e_cid["compra.item"].search(Filter.eq("pedido_id", p.id), limit=1).id)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        e.apply_db_context()
        pedidos = e["compra.pedido"].browse(ids)
        linhas = e["compra.item"].browse(itens)
        dom = Filter.in_("id", itens)
        assert set(pedidos.ids) == set(ids) and set(linhas.ids) == set(itens)
        assert all("total" not in row for row in pedidos.read())
        assert all("preco_unitario" not in row for row in linhas.read())
        assert e["compra.item"].sum_of("quantidade", dom) == 4
        for fn in (lambda: e["compra.item"].sum_of("preco_unitario", dom),
                   lambda: e["compra.item"].search(dom, order="preco_unitario desc"),
                   lambda: e["compra.item"].search_count(Filter.and_(dom, Filter.gt("preco_unitario", 0)))):
            with pytest.raises(AccessError):
                fn()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[VER_CUSTO]))
        rows = {r["id"]: r for r in pedidos.read()}
        assert rows[ids[0]]["total"] == Decimal("864.30") and "total" not in rows[ids[1]]
        rows = {r["id"]: r for r in linhas.read()}
        assert rows[itens[0]]["preco_unitario"] == Decimal("432.15") and "preco_unitario" not in rows[itens[1]]
        assert e["compra.item"].sum_of("preco_unitario", dom) == Decimal("432.15")
        assert e["compra.item"].search(dom, order="preco_unitario desc").ids == [itens[0]]
        with pytest.raises(SandboxError):
            SafeRecords(e["compra.item"].browse(itens[0]),
                        writable=False)._safe_get("preco_unitario")
        from mooduo.web.custo_exportacao_lab import caminho_permitido
        assert not caminho_permitido(e, type(pedidos), "nome")
        assert not caminho_permitido(e, type(e["fin.movimento"]), "compra_id/total")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, gids[VER_CUSTO]))
        assert all("total" not in row for row in pedidos.read())
        assert all("preco_unitario" not in row for row in linhas.read())
        with pytest.raises(AccessError):
            e["compra.item"].sum_of("preco_unitario", dom)
        # Cálculo e snapshot internos intactos; sem efeito fiscal/financeiro.
        assert e["compra.pedido"].browse(ids[0]).total == Decimal("864.30")
