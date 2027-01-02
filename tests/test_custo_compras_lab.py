"""Consulta de documentos de compra no lab: atores e valores sintéticos."""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO
from mooduo.orm.safe_api import SafeRecords
from mooduo.orm.safe_eval import SandboxError
from tests.qa_helpers import empresa_isolada, web_qa  # noqa: F401


def test_lab_compras_leitura_economica_empresa_revogacao(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Compras QA", "login": "lab.compras." + uuid4().hex[:10],
                                     "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-compras-lab"})
        # Vínculos de A/B e fonte exclusivamente sintética. Sem confirmação de pedido.
        ids, itens = [], []
        dia_painel = date(2097, 4, 2)
        for cid, preco in ((companies["A"], "432.15"), (companies["B"], "987.65")):
            e_cid = env.with_company(cid)
            p = e_cid["compra.pedido"].create({"ref": "QA-" + uuid4().hex[:10], "company_id": cid, "data": dia_painel,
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
        from types import SimpleNamespace

        from mooduo.web.custo_compras_painel_lab import dados as painel_dados
        recorte = SimpleNamespace(de=dia_painel, ate=dia_painel, estado="")
        assert all("total" not in row for row in pedidos.read())
        with pytest.raises(AccessError):
            painel_dados(e, recorte)
        from mooduo.web.custo_compras_lista_lab import projetar
        assert len(projetar(pedidos)) == 2
        assert all("total" not in r._records[0] for r in projetar(pedidos))
        assert all("preco_unitario" not in row for row in linhas.read())
        assert e["compra.item"].sum_of("quantidade", dom) == 4
        for fn in (lambda: e["compra.item"].sum_of("preco_unitario", dom),
                   lambda: e["compra.item"].search(dom, order="preco_unitario desc"),
                   lambda: e["compra.item"].search_count(Filter.and_(dom, Filter.gt("preco_unitario", 0)))):
            with pytest.raises(AccessError):
                fn()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[VER_CUSTO]))
        assert all("total" not in r._records[0] for r in projetar(pedidos))
        rows = {r["id"]: r for r in pedidos.read()}
        assert rows[ids[0]]["total"] == Decimal("864.30") and "total" not in rows[ids[1]]
        painel = painel_dados(e, recorte)
        assert painel["cards"][0]["valor"] == 1
        assert painel["cards"][2]["valor"] == Decimal("864.30")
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
            painel_dados(e, recorte)
        with pytest.raises(AccessError):
            e["compra.item"].sum_of("preco_unitario", dom)
        # Cálculo e snapshot internos intactos; sem efeito fiscal/financeiro.
        assert e["compra.pedido"].browse(ids[0]).total == Decimal("864.30")


def test_lab_compras_lista_kanban_sem_valores_e_filtros(web_qa, monkeypatch):
    from xml.etree.ElementTree import SubElement

    from mooduo.web import records as R
    from tests.qa_helpers import _admin, env_commit

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "COMPRA-LISTA-QA-" + uuid4().hex[:8]
    with env_commit(cid) as e:
        ped = e["compra.pedido"].create({"ref": tag, "item_ids": [
            ("create", {"descricao": tag, "quantidade": Decimal(2),
                        "preco_unitario": Decimal("17389.41")})]}).id
    visao = R._visao

    def custom(env, model, tipo, **kw):
        root, prim, exts = visao(env, model, tipo, **kw)
        if model == "compra.pedido" and tipo == "form":
            lst = root.find(".//field[@name='item_ids']/list")
            SubElement(lst, "field", {"name": "preco_unitario", "string": "QA ECONOMICO"})
            SubElement(root.find(".//sheet"), "field", {"name": "total", "string": "QA ECONOMICO"})
        if model == "compra.pedido" and tipo in ("list", "kanban"):
            alvo = root if tipo == "list" else root.find(".//t")
            SubElement(alvo, "field", {"name": "ref"})
            SubElement(alvo, "field", {"name": "total", "string": "QA ECONOMICO", "sum": "QA ECONOMICO"})
        return root, prim, exts

    monkeypatch.setattr(R, "_visao", custom)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)
    try:
        # O usuário QA nasce sem grupos; o painel nativo exige visibilidade
        # do app. Prove a negação nativa antes de conceder apenas Compras.
        assert web_qa.get("/compras/painel", follow_redirects=False).status_code == 404
        with _admin() as adm:
            grupo = adm.execute(
                "SELECT id FROM acesso_grupo WHERE categoria='compras' AND nome='Usuário' AND ativo"
            ).fetchone()
            assert grupo is not None, "grupo nativo Compras/Usuário ausente"
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, grupo[0]))
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                (uid, gids[VER_CUSTO]))
            for query in ("view=list", "view=kanban", "view=list&g=estado"):
                r = web_qa.get("/compras?pd=1&" + query, follow_redirects=False)
                assert r.status_code == 200, r.text[:500]
                assert tag in r.text and str(ped) in r.text
                assert ('href="/compras/painel"' in r.text) is grant
                assert "QA ECONOMICO" not in r.text and "34.778,82" not in r.text
                assert r.headers["Cache-Control"] == "private, no-store"
            for query in ("g=total", "c=total|gt|0", "s=total:0", "dp=1"):
                r = web_qa.get("/compras?pd=1&" + query, follow_redirects=False)
                assert r.status_code == 403 and r.headers["Cache-Control"] == "private, no-store"
            r = web_qa.get("/compras/painel?periodo=todos&estado=rascunho", follow_redirects=False)
            if grant:
                assert r.status_code == 200, r.text[:500]
                assert "34.778,82" in r.text and "Valor dos pedidos no recorte" in r.text
                assert 'name="meta"' not in r.text and 'name="produto"' not in r.text
                assert "dp_periodo" not in r.text
            else:
                assert r.status_code == 403 and "34.778,82" not in r.text
            assert r.headers["Cache-Control"] == "private, no-store"
            for p in ("meta=1", "responsavel=sem", "periodo=todos&periodo=mes", "estado=invalido"):
                r = web_qa.get("/compras/painel?" + p, follow_redirects=False)
                assert r.status_code == 403 and r.headers["Cache-Control"] == "private, no-store"
            r = web_qa.get(f"/compras/{ped}", follow_redirects=False)
            assert r.status_code == 200, r.text[:500]
            assert tag in r.text and "o-grid-table" in r.text and "Somente consulta." in r.text
            assert "QA ECONOMICO" not in r.text and "34.778,82" not in r.text and "17.389,41" not in r.text
            assert 'name="preco_unitario"' not in r.text and 'name="item_ids.0.preco_unitario"' not in r.text
            assert "data-grid-template" not in r.text and "data-row-modal" not in r.text
            assert 'form="record-form" class="o-btn o-btn-primary"' not in r.text
            assert r.headers["Cache-Control"] == "private, no-store"
            for url in ("/compras/novo", f"/compras/{ped}?embed=1"):
                r = web_qa.get(url, follow_redirects=False)
                assert r.status_code == 403 and r.headers["Cache-Control"] == "private, no-store"
            for url, dados in (("/compras", {"ref": "INDEVIDO"}),
                               (f"/compras/{ped}", {"ref": "INDEVIDO", "desconto_percentual": "99"}),
                               (f"/compras/{ped}/arquivar", {})):
                r = web_qa.post(url, data=dados, follow_redirects=False)
                assert r.status_code == 403 and r.headers["Cache-Control"] == "private, no-store"
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        r = web_qa.get("/compras/painel?periodo=todos", follow_redirects=False)
        assert r.status_code == 403 and r.headers["Cache-Control"] == "private, no-store"
        with env_commit(cid) as e:
            assert e["compra.pedido"].browse(ped).total == Decimal("34778.82")
            assert e["compra.pedido"].browse(ped).ref == tag
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)

