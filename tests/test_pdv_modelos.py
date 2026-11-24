"""Contrato do banco e dos models do PDV (etapa 1).

O fluxo de finalizar, troco, estoque e fechamento entra na etapa de testes do serviço.
Aqui ficam as invariantes que o banco e o model já garantem.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from mooduo.orm import Filter


def _forma(env, tipo, nome):
    achou = env["pgto.forma"].search(Filter.and_(Filter.eq("tipo", tipo), Filter.eq("company_id", env.company_id)), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def _produto(env, sku, nome, uom):
    return env["core.produto"].create({"sku": sku, "nome": nome, "uom": uom, "preco_base": "10.00"})


def _caixa(env, codigo, nome="Caixa 1"):
    return env["fin.caixa"].create({
        "codigo": codigo, "nome": nome, "balanca_ativa": True, "balanca_protocolo": "toledo", "balanca_porta": "COM3"})


def test_um_caixa_aberto_por_terminal_e_outro_terminal_abre(make_env):
    with make_env("A") as env:
        um = _caixa(env, "CX01")
        dois = _caixa(env, "CX02", "Caixa 2")
        sessao = env["fin.sessao_caixa"].create({"caixa_id": um.id, "fundo_troco": "150.00"})
        assert sessao.estado == "aberta" and sessao.fundo_troco == Decimal("150.00")
        with pytest.raises(ValueError, match="já tem um caixa aberto"):
            env["fin.sessao_caixa"].create({"caixa_id": um.id, "fundo_troco": "10"})
        outra = env["fin.sessao_caixa"].create({"caixa_id": dois.id, "fundo_troco": "0"})
        assert outra.estado == "aberta"
        with pytest.raises(ValueError, match="código CX01"):
            _caixa(env, "CX01", "Outro")


def test_item_por_peso_guarda_tres_casas_e_a_balanca(make_env):
    with make_env("A") as env:
        caixa = _caixa(env, "CX03")
        ponto = env["estoque.ponto"].search(Filter.eq("ativo", True), limit=1)
        if not ponto:
            ponto = env["estoque.ponto"].create({"nome": "Loja", "padrao": True})
        caixa.write({"ponto_estoque_id": ponto.id})
        assert caixa.balanca_protocolo == "toledo" and caixa.ponto_estoque_id == ponto.id
        produto = _produto(env, "BAN01", "Banana", "kg")
        venda = env["pos.venda"].create({
            "caixa_id": caixa.id,
            "cliente_documento": "529.982.247-25",
            "item_ids": [{
                "produto_id": produto.id, "descricao": "Banana", "uom": "kg", "quantidade": "1.255",
                "origem_quantidade": "balanca", "leitura_balanca": "001255", "balanca_estavel": True,
                "preco_unitario": "8.90"}],
        })
        item = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id))
        assert item.pesado and item.origem_quantidade == "balanca" and item.balanca_estavel is True
        assert item.quantidade == Decimal("1.255")
        assert item.subtotal == Decimal("11.17")
        assert venda.cliente_documento == "52998224725"


def test_cancelar_sem_justificativa_e_recusado(make_env):
    with make_env("A") as env:
        caixa = _caixa(env, "CX04")
        sessao = env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "20"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "sessao_id": sessao.id})
        with pytest.raises(ValueError, match="15 e 255"):
            venda.write({"estado": "cancelada"})
        with pytest.raises(ValueError, match="15 e 255"):
            venda.write({"estado": "cancelada", "justificativa": "curta"})
        venda.write({"estado": "cancelada", "justificativa": "Cliente desistiu da compra no caixa."})
        assert venda.estado == "cancelada"


def test_troco_so_em_dinheiro_e_crediario_aponta_titulo(make_env):
    with make_env("A") as env:
        caixa = _caixa(env, "CX05")
        venda = env["pos.venda"].create({"caixa_id": caixa.id})
        dinheiro = _forma(env, "dinheiro", "Dinheiro PDV")
        pix = _forma(env, "pix", "PIX PDV")
        crediario = _forma(env, "crediario", "Crediário PDV")
        env["pos.pagamento"].create({
            "venda_id": venda.id, "forma_id": dinheiro.id, "valor": "30.00", "valor_recebido": "50.00"})
        env["pos.pagamento"].create({
            "venda_id": venda.id, "forma_id": pix.id, "valor": "20.00", "valor_recebido": "20.00"})
        titulo = env["pos.pagamento"].create({
            "venda_id": venda.id, "forma_id": crediario.id, "valor": "10.00", "valor_recebido": "10.00"})
        assert titulo.troco == Decimal("0.00")
        dinheiro_pg = env["pos.pagamento"].search(Filter.eq("forma_id", dinheiro.id))
        assert dinheiro_pg.troco == Decimal("20.00")
        with pytest.raises(ValueError, match="Troco só existe"):
            env["pos.pagamento"].create({
                "venda_id": venda.id, "forma_id": pix.id, "valor": "5", "valor_recebido": "10"})
        assert titulo.movimento_id is None and titulo.parcela_id is None


def test_sangria_pede_motivo_e_grupo_define_cancelamento(make_env):
    with make_env("A") as env:
        caixa = _caixa(env, "CX06")
        sessao = env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "100"})
        with pytest.raises(ValueError, match="motivo"):
            env["fin.movimento_caixa"].create({"sessao_id": sessao.id, "tipo": "sangria", "valor": "40"})
        env["fin.movimento_caixa"].create({
            "sessao_id": sessao.id, "tipo": "sangria", "valor": "40", "motivo": "Depósito do dia"})
        grupo = env["acesso.grupo"].search(Filter.and_(Filter.eq("categoria", "pdv"), Filter.eq("nome", "Operador de caixa")), limit=1)
        if not grupo:
            grupo = env["acesso.grupo"].create({"nome": "Operador de caixa", "categoria": "pdv", "nivel": 11})
        regra = env["pos.regra_grupo"].create({"grupo_id": grupo.id, "pode_cancelar": False})
        assert regra.pode_cancelar is False
        regra.write({"pode_cancelar": True, "pode_autorizar_desconto": True})
        assert regra.pode_cancelar is True and regra.pode_autorizar_desconto is True


def test_fechamento_guarda_diferenca_por_forma(make_env):
    with make_env("A") as env:
        caixa = _caixa(env, "CX07")
        dinheiro = _forma(env, "dinheiro", "Dinheiro PDV")
        sessao = env["fin.sessao_caixa"].create({
            "caixa_id": caixa.id, "fundo_troco": "100",
            "forma_ids": [{"forma_id": dinheiro.id, "valor_sistema": "180.00", "valor_contado": "175.50"}],
        })
        linha = env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id))
        assert linha.diferenca == Decimal("-4.50")
