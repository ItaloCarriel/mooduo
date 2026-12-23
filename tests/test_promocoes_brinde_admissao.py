"""Admissão real interna, nunca usada por canal comercial nesta etapa."""
from dataclasses import replace
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_catalogo.promocoes import simular
from mooduo.addons.mooduo_entrada.promocoes_brindes import _reservar_plano
from mooduo.orm import AccessError, Environment
from tests.test_promocoes_brinde_estoque import _mov
from tests.test_promocoes_uso import _cenario, _cenario_brinde, _pedido


def _cenario_admissao(env):
    _, compra = _cenario(env)
    campanha, regra, produto = _cenario_brinde(env, compra)
    # Somente fixture: campanhas com brinde não podem ser liberadas pelo ORM.
    env.conn.execute("UPDATE catalogo_promocao SET estado='liberada' WHERE id=%s", (campanha.id,))
    ponto = env["estoque.ponto"].create({"nome": "Admissão brinde " + uuid4().hex})
    itens, ctx = _pedido(env, compra)
    regras, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
    resultado = simular(itens, regras, ctx, saldo_limites=saldos)
    assert resultado.liquido == D("100")
    assert len(resultado.brindes) == 1
    return ponto.id, produto.id, regra.id, itens, ctx, resultado.brindes


def _estoque(env, ponto, produto, quantidade=1, custo="3.50"):
    movimento = _mov(env, ponto, produto, quantidade)
    env.conn.execute("UPDATE estoque_movimento SET custo_unitario=%s WHERE id=%s", (D(custo), movimento))
    return movimento


def _admitir(env, ref, itens, ctx, plano, ponto, *, total=100, documento=None):
    return _reservar_plano(env, ref, itens, ctx, total_esperado=total,
                          brindes_esperados=plano, ponto_id=ponto,
                          documento=documento or {"pedido": "sintetico"})


def test_admissao_atomicidade_idempotencia_custo_e_cota(make_env):
    with make_env("A") as env:
        ponto, presente, regra, itens, ctx, plano = _cenario_admissao(env)
        entrada = _estoque(env, ponto, presente)
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto)
        assert uso["estado"] == "reservado"
        assert uso["liquido"] == D("100")
        assert uso["snapshot"]["brindes"][0]["custo_unitario"] == "3.5"
        assert uso["snapshot"]["brindes"][0]["ponto"] == str(ponto)
        assert env.conn.execute("SELECT quantidade_elegivel,quantidade_brinde,custo_unitario "
                                "FROM catalogo_promocao_brinde WHERE uso_id=%s", (uso["id"],)).fetchone() == (
                                    D("2"), D("1"), D("3.5"))
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1
        assert env.conn.execute("SELECT count(*) FROM estoque_movimento WHERE produto_id=%s",
                                (presente,)).fetchone()[0] == 1
        # Alteração de custo de estoque não reprecifica nem altera custo congelado.
        env.conn.execute("UPDATE estoque_movimento SET custo_unitario=5 WHERE id=%s", (entrada,))
        assert _admitir(env, ref, itens, ctx, plano, ponto) == uso
        with pytest.raises(ValueError, match="outros dados"):
            _admitir(env, ref, itens, ctx, plano, ponto, documento={"pedido": "outro"})
        with pytest.raises(ValueError, match="outros dados"):
            U.reservar(env, ref, itens, ctx, total_esperado=100, documento={"pedido": "sintetico"})
        with pytest.raises(ValueError, match="conciliação"):
            U.transicionar(env, ctx.canal, ref, "liberado")
        _, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra)] == D("3")
        ref2 = uuid4().hex
        with pytest.raises(ValueError, match="Estoque insuficiente"):
            _admitir(env, ref2, itens, ctx, plano, ponto)
        assert not U._buscar(env, env.company_id, ctx.canal, ref2)
        _, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra)] == D("3")


def test_admissao_rejeita_plano_obsoleto_e_sem_custo(make_env):
    with make_env("A") as env:
        ponto, presente, _, itens, ctx, plano = _cenario_admissao(env)
        entrada = _estoque(env, ponto, presente, custo="0")
        ref = uuid4().hex
        with pytest.raises(ValueError, match="custo unitário"):
            _admitir(env, ref, itens, ctx, plano, ponto)
        env.conn.execute("UPDATE estoque_movimento SET custo_unitario=3 WHERE id=%s", (entrada,))
        with pytest.raises(ValueError, match="plano de brindes mudou"):
            _admitir(env, ref, itens, ctx, (replace(plano[0], quantidade=D("2")),), ponto)
        with pytest.raises(ValueError, match="plano de brindes mudou"):
            _admitir(env, ref, itens, ctx, plano, ponto, total=99)
        with pytest.raises(ValueError, match="precisão"):
            _admitir(env, ref, itens, ctx, (replace(plano[0], quantidade=D(".0001")),), ponto)
        env.conn.execute("UPDATE core_produto SET controla_lote=true WHERE id=%s", (presente,))
        with pytest.raises(ValueError, match="sem controle de lote"):
            _admitir(env, ref, itens, ctx, plano, ponto)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)


def test_admissao_isolamento_ab_e_ponto_explicito(make_env):
    with make_env("A", allowed="AB") as env:
        ponto, presente, _, itens, ctx, plano = _cenario_admissao(env)
        _estoque(env, ponto, presente)
        b = next(cid for cid in env.company_ids if cid != env.company_id)
        eb = Environment(env.conn, user_id=None, company_id=b, company_ids=[b])
        eb.apply_db_context()
        ponto_b = eb["estoque.ponto"].create({"nome": "Brinde B " + uuid4().hex}).id
        env.apply_db_context()
        ref = uuid4().hex
        with pytest.raises(ValueError, match="Ponto de estoque"):
            _admitir(env, ref, itens, ctx, plano, ponto_b)
        with pytest.raises(AccessError):
            _admitir(env, ref, itens, replace(ctx, empresa=str(b)), plano, ponto)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)
        assert _admitir(env, ref, itens, ctx, plano, ponto)["estado"] == "reservado"


def test_falha_da_segunda_reserva_desfaz_primeira_e_historico(make_env):
    with make_env("A") as env:
        ponto, presente, regra, itens, ctx, plano = _cenario_admissao(env)
        _estoque(env, ponto, presente)
        ref = uuid4().hex
        dois_itens = itens + [replace(itens[0], id="2")]
        dois_brindes = plano + (replace(plano[0], item="2"),)
        with pytest.raises(ValueError, match="Estoque insuficiente"):
            _admitir(env, ref, dois_itens, ctx, dois_brindes, ponto, total=200)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_brinde WHERE regra_id=%s",
                                (regra,)).fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE regra_id=%s",
                                (regra,)).fetchone()[0] == 0
        assert _admitir(env, ref, itens, ctx, plano, ponto)["estado"] == "reservado"
