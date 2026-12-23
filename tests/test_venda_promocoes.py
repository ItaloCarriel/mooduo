"""Venda: aceitar o preço antes de reservar; faturar sem reprecificar."""
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_fatura import promocoes as P, servico as F
from mooduo.orm import Filter
from mooduo.web.fatura_web import botoes_venda
from tests.test_fatura import _cliente
from tests.test_promocoes_cadastro import criar


def _pedido(env, produto, **kw):
    return env["venda.pedido"].create({"parceiro_id": _cliente(env).id,
        "item_ids": [("create", {"produto_id": produto.id, "quantidade": 2, "preco_unitario": D(50)})], **kw})


def test_aceitar_preco_e_confirmar_uso_so_ao_lancar(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env)
        c.transicionar("liberada")
        ped = _pedido(env, produto, frete_valor=D(5))
        q = P.cotar(env, ped)
        assert q["total"] == D(95) and q["desconto"] == D(10)
        assert ped.total == D(105)
        botoes = botoes_venda(ped)
        assert q["token"] in botoes[0]["url"] and "R$ 95,00" in botoes[0]["confirm"]
        with pytest.raises(F.FaturaErro, match="Confirme|confirme"):
            F.confirmar_venda(env, ped)
        ped = F.confirmar_venda(env, ped, promocao_token=q["token"])
        assert ped.total == D(95)
        assert env.conn.execute("SELECT estado,liquido FROM catalogo_promocao_uso WHERE referencia=%s",
                                (str(ped.id),)).fetchone() == ("reservado", D(90))
        c.transicionar("encerrada")
        fat = F.faturar_venda(env, ped)
        assert fat.valor_total == D(95)
        linha = env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id),
            Filter.eq("tipo_linha", "produto"), Filter.eq("produto_id", produto.id)), limit=1)
        linha.write({"preco_unitario": D(50)})
        with pytest.raises(F.FaturaErro, match="diverge"):
            F.lancar(env, fat)
        linha.write({"preco_unitario": D(45)})
        F.lancar(env, fat)
        assert env.conn.execute("SELECT estado,liquido FROM catalogo_promocao_uso WHERE referencia=%s",
                                (str(ped.id),)).fetchone() == ("confirmado", D(90))


def test_cotacao_expirada_e_preco_congelado_de_outro_canal(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env)
        c.transicionar("liberada")
        ped = _pedido(env, produto)
        q = P.cotar(env, ped)
        c.transicionar("pausada")
        with pytest.raises(F.FaturaErro, match="confirme"):
            F.confirmar_venda(env, ped, promocao_token=q["token"])
        assert env["venda.pedido"].browse(ped.id).estado == "rascunho"
        c.transicionar("liberada")
        ped = F.confirmar_venda(env, ped, preco_congelado=True)
        assert ped.total == D(100)
        assert not env.conn.execute("SELECT 1 FROM catalogo_promocao_uso WHERE referencia=%s", (str(ped.id),)).fetchone()


def test_legado_e_descontos_manuais_nao_acumulam(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env)
        c.transicionar("liberada")
        hoje = clock.hoje(env)
        produto.write({"em_promocao": True, "preco_promocao": D(45),
                       "promocao_inicio": hoje, "promocao_fim": hoje})
        ped = _pedido(env, produto)
        q = P.cotar(env, ped)
        assert q["total"] == D(90) and not q["resultado"].descontos
        manual = _pedido(env, produto, desconto_percentual=D(5))
        assert P.cotar(env, manual) is None


def test_snapshot_frete_nao_muda_ao_refaturar(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env)
        c.transicionar("liberada")
        ped = _pedido(env, produto, frete_valor=D(5))
        ped = F.confirmar_venda(env, ped, promocao_token=P.cotar(env, ped)["token"])
        fat = F.faturar_venda(env, ped)
        F.cancelar(env, fat)
        # Cancelar apenas o rascunho preserva a reserva do pedido.
        assert P._historico(env, "vendas", ped.id)[0] == "reservado"
        ped.write({"frete_valor": D(15)})
        outra = F.faturar_venda(env, ped)
        assert outra.valor_total == D(105)
        with pytest.raises(F.FaturaErro, match="condições comerciais"):
            F.lancar(env, outra)
        assert P._historico(env, "vendas", ped.id)[0] == "reservado"
