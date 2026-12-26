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


def test_lab_custo_explicito_entrada_manual_independente(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_estoque import saldo_importacao, servico as S
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
    from mooduo.addons.mooduo_financeiro import lancamentos_auto
    from mooduo.orm.politica_custo import ALTERAR_CUSTO

    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Operador compra QA", "login": "lab.estoque.compra",
                                     "company_id": env.company_id,
                                     "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-lab-compra"})
        tag = "MAN-QA-" + uuid4().hex[:8]
        pid = env["core.produto"].create({"sku": tag, "nome": tag, "preco_base": 100,
                                         "valor_compra": Decimal("23.13")}).id
        ponto = ponto_padrao(env).id
        # O teste grava o livro fictício dentro da transação de teste,
        # mas não lança contabilidade, fatura ou título.
        custos = []
        monkeypatch.setattr(lancamentos_auto, "_lancar_compra_manual",
                            lambda e, mov: custos.append(mov.custo_unitario))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        args = dict(produto_id=pid, tipo="entrada", quantidade_=Decimal(2), motivo="compra")

        def grant(c):
            env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[c]))

        for c in (None, VER_CUSTO, VALORIZACAO, ALTERAR_CUSTO):
            if c:
                grant(c)
            with pytest.raises(AccessError, match="compra manual"):
                S.lancar(e, **args, custo_unitario=Decimal("47.25"))
        assert S.saldo(e, pid) == 0 and not custos
        livro = e["estoque.movimento"]
        tentativa = {"ponto_id": ponto, "produto_id": pid, "tipo": "entrada",
                     "quantidade": Decimal(2), "custo_unitario": Decimal("47.25"),
                     "origem": "manual", "motivo": "compra"}
        # A origem é informação, não uma credencial para simular serviço.
        for origem in ("manual", "fatura_compra", "nfe_entrada", "saldo_inicial_importacao"):
            with pytest.raises(AccessError, match="serviços de origem"):
                livro.create({**tentativa, "origem": origem})
        with pytest.raises(AccessError, match="serviços de origem"):
            livro.create_batch([tentativa, {**tentativa, "origem": "fatura_compra"}])
        with e.acesso.sistema(), pytest.raises(AccessError, match="serviços de origem"):
            livro.create(tentativa)
        with pytest.raises(AccessError, match="empresa ativa"):
            livro._registrar_lote([tentativa, {**tentativa, "company_id": companies["B"]}])
        assert not saldo_importacao.disponivel(e)
        with pytest.raises(AccessError, match="saldo inicial"):
            saldo_importacao.aplicar(e, e["core.produto"].browse(pid), {"_saldo_custo": "47,25"})
        assert S.saldo(e, pid) == 0 and not custos
        # O custo médio continua íntegro mesmo sem direito ao preço explícito.
        S.lancar(e, **args)
        assert custos == [Decimal("23.13")] and S.saldo(e, pid) == 2
        registro = livro.search(Filter.eq("produto_id", pid), limit=1)
        assert registro.custo_unitario == Decimal("23.13")
        for vals in ({"custo_unitario": Decimal("0")}, {"origem": "fatura_compra"},
                     {"quantidade": Decimal(99)}, {"company_id": companies["B"]}):
            with pytest.raises(AccessError, match="não podem ser alterados"):
                registro.write(vals)
        assert livro.browse(registro.id).custo_unitario == Decimal("23.13")
        assert S.saldo(e, pid) == 2 and custos == [Decimal("23.13")]
        for c in (VER_CUSTO, VALORIZACAO, ALTERAR_CUSTO):
            env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (u.id, gids[c]))
        grant("estoque.informar_custo")
        with pytest.raises(AccessError, match="serviços de origem"):
            livro.create(tentativa)
        with pytest.raises(AccessError, match="não podem ser alterados"):
            registro.write({"custo_unitario": Decimal("47.25")})
        for invalido in (Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("0.0000001"), Decimal("1e100")):
            with pytest.raises(S.EstoqueErro):
                S.lancar(e, **args, custo_unitario=invalido)
        S.lancar(e, **args, custo_unitario=Decimal("47.25"))
        assert custos == [Decimal("23.13"), Decimal("47.25")]
        assert S.saldo(e, pid) == 4
        assert all("custo_unitario" not in row for row in e["estoque.movimento"].search(
            Filter.eq("produto_id", pid)).read())
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, gids["estoque.informar_custo"]))
        with pytest.raises(AccessError, match="compra manual"):
            S.lancar(e, **args, custo_unitario=Decimal("33"))
        assert S.saldo(e, pid) == 4
