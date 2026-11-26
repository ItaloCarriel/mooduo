"""Venda sem cliente informado vai para o cadastro "Consumidor final" da empresa (CPF 000.000.000-00).

O cadastro é reaproveitado entre vendas e usa o endereço da própria empresa. Crediário continua exigindo
cliente cadastrado, e a venda com cliente escolhido mantém esse cliente.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _forma, _loja, _produto, _venda_com_itens


def test_venda_sem_cliente_usa_o_consumidor_final_da_empresa(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        venda = env["pos.venda"].browse([venda.id])
        consumidor = env["core.parceiro"].browse([venda.cliente_id])
        assert consumidor.nome == "Consumidor final"
        assert consumidor.cpf_cnpj == "00000000000"
        empresa = env["core.company"].browse([venda.company_id])
        assert consumidor.cidade == empresa.municipio and consumidor.estado == empresa.uf
        assert consumidor.company_id == venda.company_id
        assert venda.cliente_nome == "Consumidor final"


def test_consumidor_final_e_reaproveitado_entre_vendas(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        v1 = _venda_com_itens(env, caixa, (arroz, 1))
        S.finalizar(env, v1.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        v2 = _venda_com_itens(env, caixa, (arroz, 2))
        S.finalizar(env, v2.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        a = env["pos.venda"].browse([v1.id]).cliente_id
        b = env["pos.venda"].browse([v2.id]).cliente_id
        assert a == b
        assert len(list(env["core.parceiro"].search(Filter.eq("cpf_cnpj", "00000000000"), limit=50))) >= 1


def test_crediario_sem_cliente_continua_recusado(make_env):
    with make_env("A") as env:
        crediario = _forma(env, "crediario", "Crediário")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        with pytest.raises(ValueError, match="Crediário precisa de um cliente"):
            S.finalizar(env, venda.id, [{"forma_id": crediario.id, "valor": "10.00"}])


def test_cliente_escolhido_nao_e_trocado(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        cliente = env["core.parceiro"].create({"nome": "Maria da Silva", "tipo_pessoa": "fisica", "eh_cliente": True})
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.definir_cliente(env, venda.id, cliente.id)
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        assert env["pos.venda"].browse([venda.id]).cliente_id == cliente.id
