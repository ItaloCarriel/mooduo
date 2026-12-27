"""Relatórios HTTP e cálculo de CMV com empresas e valores exclusivamente fictícios."""
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.orm.custo_estoque_lab import VALORIZACAO
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_relatorios_produto_estoque_pdf_e_revogacao(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "REL-CUSTO-" + uuid4().hex[:10]
    with env_commit(cid) as e:
        pid = e["core.produto"].create({"sku": tag, "nome": tag, "preco_base": 15000,
                                       "valor_compra": Decimal("9817.43")}).id
        ponto = uuid4()
        e.conn.execute("INSERT INTO estoque_ponto(id,company_id,nome) VALUES (%s,%s,%s)", (ponto, cid, tag))
        # Livro de estoque sintético: sem lançamento contábil, serviço fiscal ou pagamento.
        e.conn.execute("""INSERT INTO estoque_movimento(id,company_id,ponto_id,produto_id,tipo,quantidade,origem)
                       VALUES (%s,%s,%s,%s,'entrada',2,'teste-relatorio')""", (uuid4(), cid, ponto, pid))
    with env_commit(companies["B"]) as e:
        oid = e["core.produto"].create({"sku": tag + "-B", "nome": tag + "-B", "preco_base": 20000,
                                       "valor_compra": Decimal("8765.21")}).id
    with _admin() as adm:
        adm.execute("INSERT INTO core_compartilhamento(model,record_id,company_id) VALUES ('core.produto',%s,%s)", (oid, cid))
    base = "/relatorios/lista/core.produto/precos"
    ficha = f"/relatorios/registro/core.produto/{pid}"
    ficha_b = f"/relatorios/registro/core.produto/{oid}"

    def sem_custo(r):
        assert not any(x in r.text for x in ("9817.43", "9817,43", "9.817,43", "8765.21", "8.765,21"))

    def negado(r):
        assert r.status_code == 403, r.text[:500]
        assert r.headers["Cache-Control"] == "private, no-store"
        sem_custo(r)

    try:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as e:
            gids = O.grupos_custo_parcial_do_lab(e.conn)
        for rota in (base, base + ".pdf", ficha + "/precos", ficha + "/precos.pdf",
                     "/relatorios/estoque/inventario", "/relatorios/estoque/inventario.pdf",
                     "/relatorios/lista/compra.pedido/produtos", "/relatorios/lista/core.produto/cadastro"):
            negado(web_qa.get(rota, follow_redirects=False))
        negado(web_qa.post(base + ".pdf", data={"ids": str(pid)}, follow_redirects=False))
        r = web_qa.get(ficha)
        assert r.status_code == 200 and tag in r.text and r.headers["Cache-Control"] == "private, no-store"
        assert ficha + "/precos" not in r.text
        sem_custo(r)
        pdf = web_qa.get(ficha + "/ficha.pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["Cache-Control"] == "private, no-store"
        r = web_qa.get("/estoque")
        assert r.status_code == 200 and "/relatorios/estoque/inventario" not in r.text
        # Lista de vendas com link manual de CMV não pode revelar o conjunto de pedidos.
        assert web_qa.get("/vendas?dp=1&dp_metrica=com_cmv&dp_periodo=todos", follow_redirects=False).status_code == 403
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VER_CUSTO]))
        r = web_qa.post(base, data={"ids": str(pid)})
        assert r.status_code == 200 and "9.817,43" in r.text and "8.765,21" not in r.text
        assert r.headers["Cache-Control"] == "private, no-store"
        pdf = web_qa.post(base + ".pdf", data={"ids": str(pid)})
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["Cache-Control"] == "private, no-store"
        # Custo cadastral não concede valorização do estoque.
        negado(web_qa.get("/relatorios/estoque/inventario"))
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VALORIZACAO]))
        r = web_qa.get("/relatorios/estoque/inventario")
        assert r.status_code == 200 and "19.634,86" in r.text
        negado(web_qa.post(base, data={"ids": [str(pid), str(oid)]}, follow_redirects=False))
        negado(web_qa.post(base, data={"ids": "inválido"}, follow_redirects=False))
        negado(web_qa.post(base + "?q=nao-existe", data={"ids": str(pid)}, follow_redirects=False))
        negado(web_qa.get(ficha_b + "/precos", follow_redirects=False))
        r = web_qa.get(ficha_b)
        assert r.status_code == 200 and tag + "-B" in r.text
        sem_custo(r)
        assert web_qa.get("/vendas?dp=1&dp_metrica=com_cmv&dp_periodo=todos", follow_redirects=False).status_code == 403
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VER_MARGEM]))
        # Ainda que os dois grupos estejam ativos, o caminho comercial cruzado
        # permanece bloqueado até a revisão de todas as fontes e ACLs nativas.
        negado(web_qa.get("/vendas?dp=1&dp_metrica=com_cmv&dp_periodo=todos", follow_redirects=False))
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        negado(web_qa.post(base + ".pdf", data={"ids": str(pid)}, follow_redirects=False))
        negado(web_qa.get("/relatorios/estoque/inventario.pdf"))
        sem_custo(web_qa.get(ficha))
        assert web_qa.get("/vendas?dp=1&dp_metrica=com_cmv&dp_periodo=todos", follow_redirects=False).status_code == 403
        with env_commit(cid) as e:
            assert e["core.produto"].browse(pid).valor_compra == Decimal("9817.43")
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_compartilhamento WHERE record_id=%s AND company_id=%s", (oid, cid))
        with env_commit(companies["B"]) as e:
            e["core.produto"].browse(oid).archive()


def test_lab_cmv_exige_duas_leituras_e_ignora_origem_alheia(make_env, companies, monkeypatch):
    import mooduo.web.app  # noqa: F401
    from mooduo.web import painel_comercial_executivo as P

    with make_env("A", allowed="AB") as env:
        user = env["core.user"].create({"nome": "Operador CMV QA", "login": "lab.cmv.qa",
                                       "company_id": env.company_id, "company_ids": [companies["A"], companies["B"]],
                                       "nova_senha": "descartavel-lab-27"})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=user.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        pedido, doc, own, other, conta1, conta2 = [uuid4() for _ in range(6)]
        rows = []
        for sku, base, custo in ((own, 100, 40), (other, 200, 170)):
            rows.extend([
                {"produto_id": sku, "movimento_id": doc, "tipo_linha": "produto", "total": base, "quantidade": 1},
                {"produto_id": sku, "movimento_id": doc, "tipo_linha": "custo", "sequencia": 8000,
                 "debito": custo, "credito": 0, "quantidade": 1, "conta_id": conta1},
                {"produto_id": sku, "movimento_id": doc, "tipo_linha": "custo", "sequencia": 8001,
                 "debito": 0, "credito": custo, "quantidade": 1, "conta_id": conta2},
            ])
        # Valores de teste sem criação de fatura ou movimento real. Grupos e
        # contexto são PostgreSQL reais; a fonte do cálculo é uma fixture.
        monkeypatch.setattr(P, "_lotes", lambda *_: iter([[{"id": pedido, "estado": "faturado"}]]))
        monkeypatch.setattr(P, "_registros", lambda _e, nome, *_a, **_k:
                            [{"id": doc, "venda_id": pedido}] if nome == "fin.movimento" else rows)
        monkeypatch.setattr(P, "_filtrar_produtos", lambda *_: {
            own: {"nome": "Origem A", "company_id": companies["A"]},
            other: {"nome": "Origem B", "company_id": companies["B"]},
        })
        f = SimpleNamespace(categoria=None, produto=None)
        for grant in (None, VER_MARGEM, VER_CUSTO):
            if grant:
                env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (user.id, gids[grant]))
            if grant != VER_CUSTO:
                with pytest.raises(AccessError):
                    P._cmv(e, "venda.pedido", Filter.TRUE, f)
            else:
                out = P._cmv(e, "venda.pedido", Filter.TRUE, f)
                assert out["valor"] == 100 and out["custo"] == 40 and set(out["produtos"]) == {own}
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (user.id, gids[VER_CUSTO]))
        with pytest.raises(AccessError):
            P._cmv(e, "venda.pedido", Filter.TRUE, f)


def test_lab_relatorios_compras_totais_e_modelo_nao_revisado(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "COMPRA-QA-" + uuid4().hex[:8]
    with env_commit(cid) as e:
        fornecedor = e["core.parceiro"].create({"nome": tag + "-Fornecedor", "eh_fornecedor": True}).id
        ped = e["compra.pedido"].create({"parceiro_id": fornecedor, "ref": tag,
            "item_ids": [("create", {"descricao": tag, "quantidade": Decimal(2),
                                     "preco_unitario": Decimal("17389.41")})]}).id
    with env_commit(companies["B"]) as e:
        outro = e["compra.pedido"].create({"ref": tag + "-B", "item_ids": [
            ("create", {"descricao": tag + "-B", "quantidade": Decimal(1),
                        "preco_unitario": Decimal("92345.18")})]}).id

    def negado(resp):
        assert resp.status_code == 403, resp.text[:500]
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert "34.778,82" not in resp.text and "92.345,18" not in resp.text

    rels = ["/relatorios/lista/compra.pedido/" + k for k in ("pedidos", "por_fornecedor", "produtos")]
    ficha = f"/relatorios/registro/compra.pedido/{ped}"
    individual = [f"/compras/{ped}/imprimir", f"/compras/{ped}/pdf", ficha, ficha + "/ficha.pdf"]
    try:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as e:
            gids = O.grupos_custo_parcial_do_lab(e.conn)
        for url in rels + individual:
            negado(web_qa.get(url, follow_redirects=False))
        for url in rels:
            negado(web_qa.post(url + ".pdf", data={"ids": str(ped)}, follow_redirects=False))
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VER_CUSTO]))
        for url in rels[:2]:
            r = web_qa.post(url, data={"ids": str(ped)}, follow_redirects=False)
            assert r.status_code == 200 and "34.778,82" in r.text and "92.345,18" not in r.text
            assert r.headers["Cache-Control"] == "private, no-store"
            pdf = web_qa.post(url + ".pdf", data={"ids": str(ped)}, follow_redirects=False)
            assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
            assert pdf.headers["Cache-Control"] == "private, no-store"
            for ids in ("inválido", [str(ped), str(outro)], [str(ped), str(ped)]):
                negado(web_qa.post(url, data={"ids": ids}, follow_redirects=False))
        for url in individual:
            negado(web_qa.get(url, follow_redirects=False))
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        negado(web_qa.post(rels[0] + ".pdf", data={"ids": str(ped)}, follow_redirects=False))
        with env_commit(cid) as e:
            pedido = e["compra.pedido"].browse(ped)
            assert pedido.estado == "rascunho" and pedido.total == Decimal("34778.82")
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        # Sem confirmação/fatura/estoque no ensaio.
        with env_commit(companies["B"]) as e:
            e["compra.pedido"].browse(outro).write({"estado": "cancelado"})
