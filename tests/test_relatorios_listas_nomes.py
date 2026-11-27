"""Erro 297: GET /relatorios/lista/compra.pedido/pedidos dava 500 ('UUID' object has no attribute 'display_name').

O campo many2one do registro devolve o UUID; o nome do parceiro/vendedor/comprador tem de vir do cadastro ligado.
Roda todos os relatórios das listas com dados reais (pedido com parceiro) para pegar o mesmo padrão em qualquer um.
"""

from __future__ import annotations

from decimal import Decimal as D

from tests.test_entrada import _fornecedor, _produto
from tests.test_fatura import _cliente


def _rl():
    import mooduo.web.app  # noqa: F401  (o módulo das listas importa o app; importa depois dos modelos)
    from mooduo.web import relatorios_listas as RL

    return RL


def _dados(env):
    forn, cli, prod = _fornecedor(env), _cliente(env), _produto(env, "REL-297")
    env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Mercadoria", "quantidade": D("2"), "preco_unitario": D("10")})]})
    env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("15")})]})
    return forn, cli


def test_relatorio_de_pedidos_de_compra_mostra_o_nome_do_fornecedor(make_env):
    with make_env("A") as env:
        forn, _cli = _dados(env)
        RL = _rl()
        html, n = RL._doc_pedidos(env, "compra.pedido", "compra.item", "Fornecedor", [], "parceiro_id")
        assert n >= 1 and forn.display_name in html


def test_todos_os_relatorios_das_listas_montam_com_relacoes_preenchidas(make_env):
    with make_env("A") as env:
        _dados(env)
        RL = _rl()
        for model, lista in [*RL.RELATORIOS.items(), ("estoque", RL.ESTOQUE)]:
            for chave, _rotulo, construtor in lista:
                html, _n = construtor(env, [])
                assert "<table" in html, (model, chave)
