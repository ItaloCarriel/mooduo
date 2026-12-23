"""PDV conectado: condições conhecidas antes de cobrar, sem gateways reais."""
from datetime import timedelta
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_pos_retail import servico as S, promocoes as P
from mooduo.orm import Filter
from tests.test_pdv_fluxo import _forma, _loja, _produto


def campanha(env, produto, **kw):
    agora = clock.now()
    p = env["catalogo.promocao"].create({
        "nome": "Promo caixa teste", "inicio": agora-timedelta(minutes=1),
        "fim": agora+timedelta(days=1), "tipo": "percentual", "valor": D(10), **kw})
    env["catalogo.promocao_regra"].create({"promocao_id": p.id, "produto_id": produto.id})
    p.transicionar("liberada")
    return p


def test_pagamento_condicionado_misto_sem_cobrar_preco_errado(make_env):
    with make_env("A") as env:
        caixa, _, _ = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        pix, dinheiro = _forma(env, "pix", "Pix"), _forma(env, "dinheiro", "Dinheiro")
        prod = _produto(env, "Oferta PDV teste", preco="100")
        campanha(env, prod, forma_pagamento_id=pix.id)
        S.incluir_item(env, venda.id, prod.id, 1)
        assert P.cotar(env, venda)["totais"]["total_liquido"] == D(100)
        assert P.cotar(env, venda, formas=[pix.id])["totais"]["total_liquido"] == D(90)
        assert P.cotar(env, venda, formas=[pix.id, dinheiro.id])["totais"]["total_liquido"] == D(100)
        with pytest.raises(ValueError, match="Faltam"):
            S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": 40}, {"forma_id": dinheiro.id, "valor": 50}])
        assert env["pos.pagamento"].search_count(Filter.eq("venda_id", venda.id)) == 0
        # Dois pagamentos elegíveis; simulação e finalização no mesmo preço.
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": 40}, {"forma_id": pix.id, "valor": 50}])
        venda = env["pos.venda"].browse(venda.id)
        assert venda.estado == "paga" and venda.total_liquido == D(90)
        assert env.conn.execute("SELECT estado,liquido FROM catalogo_promocao_uso WHERE referencia=%s",
                                (str(venda.id),)).fetchone() == ("confirmado", D(90))
        assert env["pos.pagamento"].search_count(Filter.eq("venda_id", venda.id)) == 2


def test_legado_sem_duplo_desconto_e_offline_sem_recalculo(make_env):
    with make_env("A") as env:
        caixa, _, _ = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        prod = _produto(env, "Legado PDV teste", preco="100")
        hoje = clock.hoje(env)
        prod.write({"em_promocao": True, "preco_promocao": D(90), "promocao_inicio": hoje, "promocao_fim": hoje})
        campanha(env, prod)
        S.incluir_item(env, venda.id, prod.id, 1)
        t = P.cotar(env, venda)
        assert t["totais"]["total_liquido"] == D(90) and not t["resultado"].descontos
        S.suspender(env, venda.id)
        # Pagamento offline já informado não é reprecificado na sincronização.
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": 100}], em_sincronizacao=True)
        assert env["pos.venda"].browse(venda.id).total_liquido == D(100)
        assert not env.conn.execute("SELECT 1 FROM catalogo_promocao_uso WHERE referencia=%s", (str(venda.id),)).fetchone()


def test_duas_formas_configuradas_autorizam_misto_sem_aceitar_terceira(make_env):
    with make_env("A") as env:
        caixa, _, _ = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        pix, dinheiro, cartao = [_forma(env, tipo, nome) for tipo, nome in (
            ("pix", "Pix"), ("dinheiro", "Dinheiro"), ("cartao_credito", "Cartão"))]
        prod = _produto(env, "Promoção múltiplas formas", preco="100")
        p = campanha(env, prod, forma_ids=[pix.id, dinheiro.id])
        assert set(p.browse(p.id).forma_ids) == {pix.id, dinheiro.id}
        S.incluir_item(env, venda.id, prod.id, 1)
        assert P.cotar(env, venda, formas=[pix.id, dinheiro.id])["totais"]["total_liquido"] == D(90)
        assert P.cotar(env, venda, formas=[pix.id, cartao.id])["totais"]["total_liquido"] == D(100)
        with pytest.raises(ValueError, match="não são editáveis"):
            p.write({"forma_ids": []})
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": 40}, {"forma_id": dinheiro.id, "valor": 50}])
        assert env["pos.venda"].browse(venda.id).total_liquido == D(90)
