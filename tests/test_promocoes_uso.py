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
