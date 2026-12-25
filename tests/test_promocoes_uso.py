"""Somente bancos sintéticos: cotas e histórico transacional de promoções."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo import clock, db
from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar, transicionar
from mooduo.orm import AccessError, Environment
from tests.test_promocoes_cadastro import criar


def _cenario(env):
    campanha, regra, produto = criar(env)
    regra.write({"limite_itens": D("2")})
    campanha.transicionar("liberada")
    return regra.id, produto.id


def _pedido(env, prod, quantidade="2"):
    return [Item("1", str(prod), "", D(quantidade), D("50"), D("20"))], Contexto(
        str(env.company_id), "pdv", clock.now())


def test_reserva_idempotente_estorno_e_cota(make_env):
    with make_env("A") as env:
        regra, prod = _cenario(env)
        itens, ctx = _pedido(env, prod)
        ref = uuid4().hex
        uso = reservar(env, ref, itens, ctx, total_esperado=90)
        assert uso["liquido"] == D("90")
        assert uso["snapshot"]["linhas"][0]["custo_unitario"] == "20"
        assert reservar(env, ref, itens, ctx, total_esperado=D("90.00"))["id"] == uso["id"]
        with pytest.raises(ValueError, match="outros dados"):
            reservar(env, ref, itens, ctx, total_esperado=100)
        with pytest.raises(ValueError, match="preço mudou"):
            reservar(env, "segunda", itens, ctx, total_esperado=90)
        with pytest.raises(ValueError, match="difere"):
            transicionar(env, "pdv", ref, "confirmado", total_confirmado=89)
        confirmado = transicionar(env, "pdv", ref, "confirmado", total_confirmado=90)
        assert confirmado["estado"] == "confirmado"
        assert transicionar(env, "pdv", ref, "confirmado", total_confirmado=90)["id"] == uso["id"]
        with pytest.raises(ValueError, match="Transição"):
            transicionar(env, "pdv", ref, "liberado")
        assert transicionar(env, "pdv", ref, "estornado")["estado"] == "estornado"
        assert transicionar(env, "pdv", ref, "estornado")["estado"] == "estornado"
        with pytest.raises(ValueError, match="encerrada"):
            reservar(env, ref, itens, ctx, total_esperado=90)
        assert reservar(env, "terceira", itens, ctx, total_esperado=90)["estado"] == "reservado"
        count = env.conn.execute("SELECT count(*) FROM catalogo_promocao_consumo WHERE regra_id=%s",
                                 (regra,)).fetchone()[0]
        assert count == 2


def test_liberar_e_isolamento_com_acesso_multiempresa(make_env):
    ref = uuid4().hex
    with make_env("A", rollback=False) as env:
        _, prod = _cenario(env)
        itens, ctx = _pedido(env, prod)
        reservar(env, ref, itens, ctx, total_esperado=90)
        transicionar(env, "pdv", ref, "liberado")
        assert reservar(env, ref + "-2", itens, ctx, total_esperado=90)["estado"] == "reservado"
    with make_env("B", allowed="AB") as env:
        with pytest.raises(AccessError):
            reservar(env, ref, itens, ctx, total_esperado=90)
        with pytest.raises(ValueError, match="nesta empresa"):
            transicionar(env, "pdv", ref, "liberado")
    with make_env("B") as env:
        count = env.conn.execute("SELECT count(*) FROM catalogo_promocao_uso WHERE referencia=%s",
                                 (ref,)).fetchone()[0]
        assert count == 0


def test_dois_caixas_disputam_ultima_cota(make_env):
    with make_env("A", rollback=False) as env:
        _, prod = _cenario(env)
        cid = env.company_id
    def caixa(ref):
        with db.connect() as conn, conn.transaction():
            env = Environment(conn, user_id=None, company_id=cid, company_ids=[cid])
            env.apply_db_context()
            itens, ctx = _pedido(env, prod)
            try:
                reservar(env, ref, itens, ctx, total_esperado=90)
            except ValueError as exc:
                assert "preço mudou" in str(exc)
                return "recalcular"
            return "reservado"
    with ThreadPoolExecutor(2) as pool:
        resultados = list(pool.map(caixa, [uuid4().hex, uuid4().hex]))
    assert sorted(resultados) == ["recalcular", "reservado"]



def test_snapshot_documento_adicional_faz_parte_da_idempotencia(make_env):
    with make_env("A") as env:
        _, prod = _cenario(env)
        itens, ctx = _pedido(env, prod)
        ref = uuid4().hex
        doc = {"frete": "5.00", "parceiro": uuid4().hex}
        uso = reservar(env, ref, itens, ctx, total_esperado=90, documento=doc)
        assert uso["snapshot"]["documento"] == doc
        assert reservar(env, ref, itens, ctx, total_esperado=90, documento=doc)["id"] == uso["id"]
        with pytest.raises(ValueError, match="outros dados"):
            reservar(env, ref, itens, ctx, total_esperado=90, documento={**doc, "frete": "15.00"})


def _cenario_brinde(env, produto):
    from datetime import timedelta

    agora = clock.now()
    campanha = env["catalogo.promocao"].create({
        "nome": "Brinde sintético", "inicio": agora - timedelta(minutes=1),
        "fim": agora + timedelta(days=1), "tipo": "brinde", "prioridade": 100,
    })
    presente = env["core.produto"].create({
        "nome": "Brinde teste", "sku": "BRINDE-" + uuid4().hex,
        "preco_base": D("7"), "company_id": env.company_id,
    })
    regra = env["catalogo.promocao_regra"].create({
        "promocao_id": campanha.id, "produto_id": produto,
        "produto_brinde_id": presente.id, "quantidade_brinde": D("1"),
        "limite_itens": D("5"),
    })
    return campanha, regra, presente


def test_brinde_sem_fluxo_nao_bloqueia_descontos(make_env):
    from dataclasses import replace

    from mooduo.addons.mooduo_catalogo.promocoes_uso import prever, prever_independentes

    with make_env("A") as env:
        _, prod = _cenario(env)
        campanha, _, _ = _cenario_brinde(env, prod)
        with pytest.raises(ValueError, match="reserva de estoque"):
            campanha.transicionar("liberada")
        # Uma importação antiga pode ter deixado a campanha liberada.
        # Seu benefício indisponível não pode suprimir o desconto válido.
        env.conn.execute("UPDATE catalogo_promocao SET estado='liberada' WHERE id=%s", (campanha.id,))
        itens, ctx = _pedido(env, prod)
        for canal in ("pdv", "vendas", "ecommerce"):
            contexto = replace(ctx, canal=canal)
            cotacao = prever(env, itens, contexto)
            assert cotacao.liquido == D("90")
            assert not cotacao.brindes
            assert prever_independentes(env, itens, contexto) == [cotacao]
        uso = reservar(env, uuid4().hex, itens, ctx, total_esperado=90)
        assert uso["liquido"] == D("90")
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 0


def test_intencao_brinde_cota_elegivel_separada_do_desconto(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_uso import _regras_e_saldos
    from psycopg.errors import ForeignKeyViolation

    with make_env("A") as env:
        _, prod = _cenario(env)
        campanha, regra, presente = _cenario_brinde(env, prod)
        env.conn.execute("UPDATE catalogo_promocao SET estado='liberada' WHERE id=%s", (campanha.id,))
        itens, ctx = _pedido(env, prod)
        ref = uuid4().hex
        uso = reservar(env, ref, itens, ctx, total_esperado=90)
        # Ledger sintético do futuro fluxo; nenhuma promessa ou saída de estoque.
        sql = ("INSERT INTO catalogo_promocao_brinde "
               "(company_id,uso_id,regra_id,item,produto_id,quantidade_elegivel,quantidade_brinde,custo_unitario) "
               "VALUES (%s,%s,%s,'1',%s,2,1,3.5)")
        with pytest.raises(ForeignKeyViolation), env.conn.transaction():
            env.conn.execute(sql, (env.company_id, uso["id"], regra.id, prod))
        env.conn.execute(sql, (env.company_id, uso["id"], regra.id, presente.id))
        _, saldos, _ = _regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra.id)] == D("3")  # duas elegíveis, não uma de brinde
        with pytest.raises(ValueError, match="conciliação fiscal"):
            transicionar(env, "pdv", ref, "confirmado", total_confirmado=90)
        with pytest.raises(ValueError, match="conciliação fiscal"):
            transicionar(env, "pdv", ref, "liberado")
        _, saldos, _ = _regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra.id)] == D("3")
        # Só simula estados que o futuro fluxo dedicado deverá provar.
        env.conn.execute("UPDATE catalogo_promocao_uso SET estado='confirmado', confirmado_em=now() WHERE id=%s",
                         (uso["id"],))
        with pytest.raises(ValueError, match="conciliação fiscal"):
            transicionar(env, "pdv", ref, "estornado")
        _, saldos, _ = _regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra.id)] == D("3")
        env.conn.execute("UPDATE catalogo_promocao_uso SET estado='estornado', encerrado_em=now() WHERE id=%s",
                         (uso["id"],))
        _, saldos, _ = _regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra.id)] == D("5")
        assert env.conn.execute("SELECT custo_unitario FROM catalogo_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == D("3.5")


def test_identidade_mudou_antes_de_reservar_e_nao_reaproveita_snapshot(make_env):
    from dataclasses import replace
    from mooduo.addons.mooduo_catalogo import promocoes_uso as uso
    from tests.test_promocoes_cadastro import criar

    with make_env("A") as env:
        campanha, _, prod = criar(env, exige_cliente_identificado=True)
        campanha.transicionar("liberada")
        cli = env["core.parceiro"].create({"nome": "Cliente sintético A", "eh_cliente": True})
        outro = env["core.parceiro"].create({"nome": "Cliente sintético B", "eh_cliente": True})
        itens = [Item("1", str(prod.id), "", D(2), D(50), D(20))]
        ctx = Contexto(str(env.company_id), "pdv", clock.now(), cliente_id=str(cli.id))
        assert uso.prever(env, itens, ctx).liquido == D(90)
        cli.write({"ativo": False})
        with pytest.raises(ValueError, match="cadastro do cliente mudou"):
            uso.reservar(env, "cliente-mudou", itens, ctx, total_esperado=D(90))
        assert uso._buscar(env, env.company_id, "pdv", "cliente-mudou") is None
        cli.write({"ativo": True})
        r = uso.reservar(env, "cliente-mudou", itens, ctx, total_esperado=D(90))
        assert r["snapshot"]["cliente_id"] == str(cli.id)
        with pytest.raises(ValueError, match="outros dados"):
            uso.reservar(env, "cliente-mudou", itens, replace(ctx, cliente_id=str(outro.id)), total_esperado=D(90))


def test_cliente_identificado_rejeita_outra_empresa_e_marcador_zero(make_env, companies):
    from mooduo.addons.mooduo_catalogo.promocoes_identidade import cliente_identificado

    from types import SimpleNamespace
    from mooduo.addons.mooduo_pos_retail.servico import consumidor_padrao

    with make_env("A", allowed="AB") as env:
        p = env["core.parceiro"].create({"nome": "Cliente sintético válido", "eh_cliente": True})
        g = consumidor_padrao(env, SimpleNamespace(company_id=env.company_id))
        g.write({"nome": "Cadastro genérico sintético"})
        assert cliente_identificado(env, p.id) == str(p.id)
        assert not cliente_identificado(env, g.id)
        outra = env.with_company(companies["B"])
        assert not cliente_identificado(outra, p.id)
