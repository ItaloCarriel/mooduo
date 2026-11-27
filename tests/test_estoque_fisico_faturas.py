"""Estoque físico das faturas: venda baixa, estorno devolve, sem duplicar com a OS e sem mexer em serviço."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_fatura import estoque as FE
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


def _entrada(env, prod, qtd, custo):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao

    env["estoque.movimento"].create({"ponto_id": ponto_padrao(env).id, "produto_id": prod.id, "tipo": "entrada",
                                     "quantidade": D(str(qtd)), "custo_unitario": D(str(custo)), "origem": "teste",
                                     "criado_em": clock.now()})


def _fatura_venda(env, cli, prod, qtd, preco="10", lancar=True):
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D(str(qtd)), "preco_unitario": D(preco)})]})
    fat = F.faturar_venda(env, F.confirmar_venda(env, ped))
    return F.lancar(env, fat) if lancar else fat


def _do_documento(env, origem, doc_id):
    return list(env["estoque.movimento"].search(Filter.and_(Filter.eq("origem", origem), Filter.eq("origem_id", doc_id)), limit=100))


def test_fatura_de_venda_baixa_o_estoque_pelo_custo_medio_uma_vez(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FIS-1", valor_compra=D("4.00"))
        _entrada(env, prod, 10, "4.00")
        fat = _fatura_venda(env, cli, prod, 3)
        [m] = _do_documento(env, FE.ORIGEM_VENDA, fat.id)
        assert m.quantidade == D("-3") and m.tipo == "saida" and m.custo_unitario == D("4.000000")
        assert E.saldo(env, prod.id) == D("7")
        assert FE.acompanhar(env, env["fin.movimento"].browse([fat.id])) == 0          # de novo: não duplica
        assert E.saldo(env, prod.id) == D("7")


def test_fatura_em_rascunho_nao_baixa_e_cancelar_o_rascunho_nao_mexe(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FIS-2", valor_compra=D("4.00"))
        _entrada(env, prod, 10, "4.00")
        fat = _fatura_venda(env, cli, prod, 2, lancar=False)
        assert E.saldo(env, prod.id) == D("10")
        F.cancelar(env, fat)
        assert E.saldo(env, prod.id) == D("10")


def test_estornar_a_fatura_devolve_ao_estoque_uma_vez_e_pelo_mesmo_custo(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FIS-3", valor_compra=D("4.00"))
        _entrada(env, prod, 10, "4.00")
        fat = _fatura_venda(env, cli, prod, 4)
        assert E.saldo(env, prod.id) == D("6")
        rev = F.estornar_movimento(env, fat)
        assert E.saldo(env, prod.id) == D("10")
        [e] = _do_documento(env, FE.ORIGEM_VENDA + FE.SUFIXO_ESTORNO, rev.id)
        assert e.tipo == "estorno" and e.quantidade == D("4") and e.custo_unitario == D("4.000000")
        assert F.estornar_movimento(env, env["fin.movimento"].browse([fat.id])) is None      # o estorno é um só
        assert FE.desfazer(env, env["fin.movimento"].browse([rev.id])) == 0
        assert E.saldo(env, prod.id) == D("10")


def test_venda_sem_saldo_nao_trava_a_fatura(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FIS-4", valor_compra=D("4.00"))
        fat = _fatura_venda(env, cli, prod, 2)
        assert fat.estado == "lancado" and E.saldo(env, prod.id) == D("-2")


def test_servico_e_tipo_sem_estoque_nao_baixam(make_env):
    with make_env("A") as env:
        R.semear_tipos(env)
        tipo = env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", "09"), Filter.is_null("company_id")), limit=1)
        cli = _cliente(env)
        servico = _produto(env, "FIS-SERV", valor_compra=D("1.00"), tipo_produto=tipo.id)
        fat = _fatura_venda(env, cli, servico, 1)
        assert fat.estado == "lancado" and _do_documento(env, FE.ORIGEM_VENDA, fat.id) == []


def test_fatura_da_ordem_de_servico_nao_baixa_de_novo(make_env):
    from mooduo.addons.mooduo_service import servico as OS
    from tests.test_servico import _cliente as _cli_os
    from tests.test_servico import _os
    from tests.test_servico import _produto as _prod_os

    with make_env("A") as env:
        cli = _cli_os(env, documento="12345678909")
        peca = _prod_os(env, "FIS-PECA", valor_compra=D("4"))
        env["estoque.ponto"].create({"nome": "Oficina", "padrao": True})
        _entrada(env, peca, 10, "4.00")
        ordem = _os(env, cli, item_ids=[("create", {"produto_id": peca.id, "tipo": "peca", "quantidade": D("2"),
                                                    "preco_unitario": D("10")})])
        mov = OS.receber(env, ordem)
        assert mov.estado == "lancado"
        assert _do_documento(env, FE.ORIGEM_VENDA, mov.id) == []        # quem baixou foi a OS
        assert E.saldo(env, peca.id) == D("8")                           # 10 − 2, uma vez só


def test_comanda_do_restaurante_baixa_o_estoque_ao_faturar_uma_vez(make_env):
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT
    from mooduo.addons.mooduo_pos_restaurant import servico as RS
    from tests.test_restaurante import _comanda_paga

    with make_env("A") as env:
        comanda, prod = _comanda_paga(env, "FIS-C", preco="40")              # 2 pratos
        _entrada(env, prod, 10, "3.00")
        RS.fechar_comanda(env, comanda.id)
        mov = FT.faturar_comanda(env, comanda.id)
        [baixa] = _do_documento(env, FE.ORIGEM_VENDA, mov.id)
        assert baixa.quantidade == D("-2") and baixa.custo_unitario == D("3.000000") and E.saldo(env, prod.id) == D("8")
        assert FT.faturar_comanda(env, comanda.id).id == mov.id
        assert len(_do_documento(env, FE.ORIGEM_VENDA, mov.id)) == 1 and E.saldo(env, prod.id) == D("8")
