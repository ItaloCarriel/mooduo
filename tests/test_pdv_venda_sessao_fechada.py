"""Venda do PDV que ficou em andamento (ou suspensa) quando o caixa foi fechado.

Antes, ao reabrir o caixa, o item entrava nessa venda presa à sessão fechada e finalizar recusava com "O caixa desta
venda já foi fechado" mesmo com o caixa aberto. Agora a venda sem pagamento passa para a sessão aberta e é paga nela.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter


def _forma(env, tipo, nome):
    achou = env["pgto.forma"].search(Filter.eq("tipo", tipo), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def _loja(env):
    ponto = env["estoque.ponto"].create({"nome": f"Loja {uuid.uuid4().hex[:6]}", "padrao": True, "ativo": True})
    caixa = env["fin.caixa"].create({"codigo": f"CX{uuid.uuid4().hex[:4].upper()}", "nome": "Caixa 1",
                                     "ponto_estoque_id": ponto.id})
    sessao = env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "100.00"})
    return caixa, sessao


def _produto(env):
    return env["core.produto"].create({"sku": f"P{uuid.uuid4().hex[:8].upper()}", "nome": "Arroz", "uom": "un",
                                       "preco_base": "10.00"})


def _fechar_e_reabrir(env, caixa, sessao, dinheiro):
    S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("100.00")})
    return env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "50.00"})


def test_rascunho_da_sessao_fechada_vai_para_a_sessao_aberta(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 1)
        nova = _fechar_e_reabrir(env, caixa, sessao, dinheiro)
        mesma = S.venda_do_caixa(env, caixa.id)
        assert mesma.id == venda.id and mesma.sessao_id == nova.id
        S.incluir_item(env, venda.id, arroz.id, 1)
        r = S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        assert env["pos.venda"].browse([venda.id]).estado == "paga" and r["total"] == Decimal("20.00")
        movs = env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", nova.id),
                                                            Filter.eq("tipo", "venda")), limit=5)
        assert len(list(movs)) == 1


def test_suspensa_da_sessao_fechada_e_retomada_e_paga_na_sessao_aberta(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 1)
        S.suspender(env, venda.id)
        nova = _fechar_e_reabrir(env, caixa, sessao, dinheiro)
        S.retomar(env, venda.id)
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and v.sessao_id == nova.id


def test_sem_sessao_aberta_continua_recusando(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 1)
        S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("100.00")})
        with pytest.raises(ValueError, match="já foi fechado"):
            S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
