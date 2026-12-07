"""Plano A Pagar/A Receber, etapa 2: rastro do abatimento (defeitos c e d do parecer do Contador).

Todo abatimento grava ``fin.parcela_baixa``: a soma das baixas vivas é o ``pago`` de cada parcela. O estorno da
devolução desfaz só o que ela aplicou. O crediário parcial do PDV mantém o ``valor`` da parcela e aumenta o ``pago``."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_devolucao_modulos import _entrada, _linha
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


def _parcelas(env, mov):
    return sorted(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=50),
                  key=lambda p: (p.numero or 0, str(p.vencimento)))


def _baixas_vivas(env, parcela_id):
    return list(env["fin.parcela_baixa"].search(Filter.and_(Filter.eq("parcela_id", parcela_id),
                                                            Filter.eq("estornada", False)), limit=100))


def _soma_baixas_igual_pago(env, mov):
    for p in _parcelas(env, mov):
        if p.situacao == "cancelada":
            continue
        assert sum((b.valor for b in _baixas_vivas(env, p.id)), D("0")) == p.pago, (p.numero, p.pago)


def _venda_em_duas(env):
    """Venda de 100 (10 × 10) em duas parcelas de 50 (30 e 60 dias)."""
    cond = env["pgto.condicao"].create({"nome": "30/60 rastro", "linha_ids": [
        {"ordem": 1, "dias": 30, "percentual": D("50")}, {"ordem": 2, "dias": 60, "percentual": D("50")}]})
    cli = _cliente(env)
    prod = _produto(env, "RASTRO-1", valor_compra=D("4.00"))
    _entrada(env, prod, 20, "4.00")
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "condicao_id": cond.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("10"), "preco_unitario": D("10")})]})
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    assert [p.valor for p in _parcelas(env, fat)] == [D("50.00"), D("50.00")]
    return fat


def test_devolucao_grava_baixa_na_original_e_na_propria(make_env):
    with make_env("A") as env:
        fat = _venda_em_duas(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")       # abate 30
        p1, p2 = _parcelas(env, fat)
        assert (p1.pago, p1.saldo, p2.pago) == (D("30.00"), D("20.00"), D("0"))
        [b] = _baixas_vivas(env, p1.id)
        assert b.pagamento_id == dev.id and b.valor == D("30.00")
        [pdev] = _parcelas(env, dev)
        [bd] = _baixas_vivas(env, pdev.id)
        assert pdev.situacao == "paga" and bd.pagamento_id == dev.id and bd.valor == D("30.00")
        _soma_baixas_igual_pago(env, fat)
        _soma_baixas_igual_pago(env, dev)


def test_estornar_devolucao_nao_reabre_a_baixa_em_dinheiro_feita_depois(make_env):
    with make_env("A") as env:
        fat = _venda_em_duas(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")       # abate 30 da 1ª
        dia = F.diarios_de_pagamento(env)[0]
        contra = next(ln for ln in F._linhas(env, fat) if ln.tipo_linha == "contrapartida")
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("70"))                       # 20 da 1ª + 50 da 2ª
        assert all(p.situacao == "paga" for p in _parcelas(env, fat))
        DV.estornar_devolucao(env, dev.id)
        p1, p2 = _parcelas(env, fat)
        # só o que a devolução abateu volta: a 1ª reabre 30; a 2ª, paga em dinheiro, continua paga
        assert (p1.situacao, p1.pago, p1.saldo) == ("aberta", D("20.00"), D("30.00"))
        assert (p2.situacao, p2.pago) == ("paga", D("50.00"))
        assert all(b.pagamento_id == pag.id for p in (p1, p2) for b in _baixas_vivas(env, p.id))
        assert not env["fin.movimento"].browse([pag.id]).estornado
        _soma_baixas_igual_pago(env, fat)

def test_estornar_devolucao_de_fatura_nao_paga_reabre_a_original_e_estorna_as_baixas(make_env):
    with make_env("A") as env:
        fat = _venda_em_duas(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")       # abate 30 da 1ª
        [b] = _baixas_vivas(env, _parcelas(env, fat)[0].id)
        DV.estornar_devolucao(env, dev.id)
        p1, p2 = _parcelas(env, fat)
        assert (p1.situacao, p1.pago, p1.saldo) == ("aberta", D("0"), D("50.00"))
        assert (p2.situacao, p2.pago) == ("aberta", D("0"))
        assert env["fin.parcela_baixa"].browse([b.id]).estornada
        assert not _baixas_vivas(env, p1.id)
        _soma_baixas_igual_pago(env, fat)


def test_estornar_a_original_nao_trata_a_devolucao_como_pagamento(make_env):
    with make_env("A") as env:
        fat = _venda_em_duas(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "1"}, "Produto com defeito")
        assert dev not in F._pagamentos_da_fatura(env, fat)
        assert not F._pagamentos_da_fatura(env, fat)


def test_crediario_parcial_no_pdv_mantem_valor_e_aumenta_pago(make_env):
    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
    from tests.test_pdv_fluxo import _produto as _produto_pdv

    with make_env("A") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        pix = _forma(env, "pix", "PIX")
        crediario = _forma(env, "crediario", "Crediário (loja)")
        cliente = env["core.parceiro"].create({"nome": "Cliente crediário parcial"})
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))                        # 20,00
        S.definir_cliente(env, venda.id, cliente.id)
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "5.00"},
                                    {"forma_id": crediario.id, "valor": "15.00"}], ignorar_bloqueio=True)
        v = env["pos.venda"].browse([venda.id])
        fatura = env["fin.movimento"].browse([v.movimento_id])
        [parcela] = _parcelas(env, fatura)
        assert (parcela.valor, parcela.pago, parcela.saldo, parcela.situacao) == (D("20.00"), D("5.00"), D("15.00"), "aberta")
        [b] = _baixas_vivas(env, parcela.id)
        assert b.valor == D("5.00")
        _soma_baixas_igual_pago(env, fatura)
