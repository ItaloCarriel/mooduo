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



def test_cancelamento_integral_sem_faturamento_libera_cota(make_env):
    with make_env("A") as env:
        c, regra, produto = criar(env)
        regra.write({"limite_itens": D(2)})
        c.transicionar("liberada")
        ped = _pedido(env, produto)
        ped = F.confirmar_venda(env, ped, promocao_token=P.cotar(env, ped)["token"])
        fat = F.faturar_venda(env, ped)
        outro = _pedido(env, produto)
        assert P.cotar(env, outro) is None
        with pytest.raises(F.FaturaErro, match="utilize"):
            ped.write({"estado": "cancelado"})
        with pytest.raises(F.FaturaErro, match="Cancele primeiro"):
            P.cancelar_sem_faturamento(env, ped)
        F.cancelar(env, fat)
        assert P._historico(env, "vendas", ped.id)[0] == "reservado"
        assert any(b["url"].endswith("/cancelar-promocao") for b in botoes_venda(ped))
        car = env["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        ped = P.cancelar_sem_faturamento(env, ped)
        assert ped.estado == "cancelado"
        assert P._historico(env, "vendas", ped.id)[0] == "liberado"
        assert env["ped.carrinho"].browse(car.id).estado == "cancelado"
        assert P.cotar(env, outro)["total"] == D(90)
        assert P.cancelar_sem_faturamento(env, ped).estado == "cancelado"
        with pytest.raises(F.FaturaErro, match="pedido cancelado"):
            F.reabrir_carrinho(env, car)
        with pytest.raises(F.FaturaErro, match="Confirme"):
            F.faturar_venda(env, ped)


def test_cancelamento_nao_libera_pedido_com_entrega_ou_fatura_lancada(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env)
        c.transicionar("liberada")
        ped = _pedido(env, produto)
        ped = F.confirmar_venda(env, ped, promocao_token=P.cotar(env, ped)["token"])
        fat = F.faturar_venda(env, ped)
        F.cancelar(env, fat)
        car = env["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        it = env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id), limit=1)
        F.registrar_no_carrinho(env, car, {it.id: 1})
        with pytest.raises(F.FaturaErro, match="entrega registrada"):
            P.cancelar_sem_faturamento(env, ped)
        assert P._historico(env, "vendas", ped.id)[0] == "reservado"
        fat = F.faturar_venda(env, ped)
        F.lancar(env, fat)
        with pytest.raises(F.FaturaErro, match="não faturados"):
            P.cancelar_sem_faturamento(env, env["venda.pedido"].browse(ped.id))
        assert P._historico(env, "vendas", ped.id)[0] == "confirmado"


def test_painel_liquido_devolucao_parcial_e_estorno_preserva_cota(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_relatorios import resumo
    from mooduo.addons.mooduo_fatura import devolucao as DV
    from tests.test_devolucao_modulos import _entrada

    with make_env("A") as env:
        c, regra, produto = criar(env)
        produto.write({"valor_compra": D(20)})
        _entrada(env, produto, 20, 20)
        regra.write({"limite_itens": D(2)})
        c.transicionar("liberada")
        ped = _pedido(env, produto)
        ped = F.confirmar_venda(env, ped, promocao_token=P.cotar(env, ped)["token"])
        fat = F.lancar(env, F.faturar_venda(env, ped))
        hoje = clock.hoje(env)

        def indicadores():
            r = resumo(env, hoje, hoje, "ativa", "vendas")
            return tuple(r[k] for k in ("receita", "desconto", "margem"))

        antes = indicadores()
        # A margem utiliza o custo histórico; não muda com o cadastro.
        linha = DV.itens_devolviveis(env, fat.id)[0]["linha_id"]
        dev = DV.devolver(env, fat.id, {linha: "1"}, "Devolução de teste")
        assert dev.valor_total == D(45)
        assert indicadores() == (antes[0] - 45, antes[1] - 5, antes[2] - 25)
        # A devolução contábil não comprova restituição do dinheiro nem libera cota.
        assert P._historico(env, "vendas", ped.id)[0] == "confirmado"
        assert P.cotar(env, _pedido(env, produto)) is None
        DV.estornar_devolucao(env, dev.id)
        assert indicadores() == antes
        DV.devolver(env, fat.id, {linha: "2"}, "Devolução integral de teste")
        assert indicadores() == (antes[0] - 90, antes[1] - 10, antes[2] - 50)
        assert P._historico(env, "vendas", ped.id)[0] == "confirmado"
        assert P.cotar(env, _pedido(env, produto)) is None


def test_estorno_contabil_da_fatura_reduz_receita_mas_nao_libera_cota(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_relatorios import resumo

    with make_env("A") as env:
        c, regra, produto = criar(env)
        regra.write({"limite_itens": D(2)})
        c.transicionar("liberada")
        ped = _pedido(env, produto)
        ped = F.confirmar_venda(env, ped, promocao_token=P.cotar(env, ped)["token"])
        fat = F.lancar(env, F.faturar_venda(env, ped))
        hoje = clock.hoje(env)
        antes = resumo(env, hoje, hoje, "ativa", "vendas")
        F.estornar_movimento(env, fat)
        depois = resumo(env, hoje, hoje, "ativa", "vendas")
        assert depois["receita"] == antes["receita"] - 90
        assert depois["desconto"] == antes["desconto"] - 10
        assert P._historico(env, "vendas", ped.id)[0] == "confirmado"
        assert P.cotar(env, _pedido(env, produto)) is None


def test_cupom_do_catalogo_e_separado_do_cupom_de_entregas(make_env):
    with make_env("A") as env:
        c, _, produto = criar(env, cupom="NATAL10")
        c.transicionar("liberada")
        ped = _pedido(env, produto, cupom_codigo="NATAL10")
        assert P.cotar(env, ped) is None
        ped.write({"cupom_promocao": "natal10"})
        cotacao = P.cotar(env, ped)
        assert cotacao["total"] == D(90)
        ped.write({"cupom_promocao": "outro"})
        with pytest.raises(F.FaturaErro, match="confirme"):
            F.confirmar_venda(env, ped, promocao_token=cotacao["token"])
        assert ped.browse(ped.id).estado == "rascunho"
        ped.write({"cupom_promocao": "NATAL10", "cupom_desconto_valor": D(20)})
        assert P.cotar(env, ped) is None  # cupom de Entregas não acumula


def test_piso_cumulativo_preservado_na_cotacao_reserva_e_fatura(make_env):
    from datetime import timedelta

    with make_env("A") as env:
        alta, regra, produto = criar(env, valor=D(5), prioridade=20, acumulavel=True)
        regra.write({"preco_minimo": D(45)})
        baixa = env["catalogo.promocao"].create({
            "nome": "Campanha cumulativa teste", "inicio": clock.now()-timedelta(minutes=1),
            "fim": clock.now()+timedelta(days=1), "tipo": "percentual",
            "valor": D(10), "prioridade": 10, "acumulavel": True,
        })
        r_baixa = env["catalogo.promocao_regra"].create({
            "promocao_id": baixa.id, "produto_id": produto.id, "limite_itens": D(2),
        })
        alta.transicionar("liberada")
        baixa.transicionar("liberada")
        ped = _pedido(env, produto)
        q = P.cotar(env, ped)
        assert q["total"] == D(95)
        item = P._itens(env, ped)[0]
        assert q["resultado"].alertas == (f"{r_baixa.id}:{item.id}:preco_minimo",)
        ped = F.confirmar_venda(env, ped, promocao_token=q["token"])
        assert ped.total == D(95)
        fat = F.faturar_venda(env, ped)
        assert fat.valor_total == D(95)
        F.lancar(env, fat)
        uso = env.conn.execute("SELECT id,estado,liquido,snapshot FROM catalogo_promocao_uso WHERE referencia=%s",
                               (str(ped.id),)).fetchone()
        assert uso[1:3] == ("confirmado", D(95))
        assert [b["regra"] for b in uso[3]["descontos"]] == [str(regra.id)]
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_consumo WHERE regra_id=%s AND uso_id=%s",
                                (r_baixa.id, uso[0])).fetchone()[0] == 0


def test_cliente_identificado_cotacao_identidade_nao_apenas_total(make_env):
    with make_env("A") as env:
        campanha, _, produto = criar(env, exige_cliente_identificado=True)
        campanha.transicionar("liberada")
        ped = _pedido(env, produto)
        cotacao = P.cotar(env, ped)
        assert cotacao["total"] == D(90)
        outro = _cliente(env)
        ped.write({"parceiro_id": outro.id})
        nova = P.cotar(env, ped)
        assert nova["total"] == cotacao["total"] and nova["token"] != cotacao["token"]
        with pytest.raises(F.FaturaErro, match="confirme"):
            F.confirmar_venda(env, ped, promocao_token=cotacao["token"])
        ped = F.confirmar_venda(env, ped, promocao_token=nova["token"])
        assert ped.total == D(90)
        assert P._historico(env, "vendas", ped.id)[2]["cliente_id"] == str(outro.id)
        generico = env["core.parceiro"].create({"nome": "Consumidor final", "eh_cliente": True})
        ped = _pedido(env, produto)
        ped.write({"parceiro_id": generico.id})
        assert P.cotar(env, ped) is None
