"""Contrato de projeção; não prova integração nos canais."""
from decimal import Decimal

import pytest

from mooduo.orm import politica_custo as P


@pytest.mark.parametrize("acao", ["ler", "filtrar", "ordenar", "agrupar", "somar", "exportar"])
def test_leitura_e_canais_indiretos_exigem_os_mesmos_direitos(acao):
    custo = {P.VER_CUSTO}.__contains__
    margem = {P.VER_MARGEM}.__contains__
    ambos = {P.VER_CUSTO, P.VER_MARGEM}.__contains__
    nada = set().__contains__
    assert P.pode_campo_produto("preco_base", acao, nada)
    for campo in ("valor_compra", "custo_medio_compra", "valor_compra_anterior", "custo_varejo", "custo_atacado"):
        assert not P.pode_campo_produto(campo, acao, nada)
        assert not P.pode_campo_produto(campo, acao, margem)
        assert P.pode_campo_produto(campo, acao, custo)
    for campo in ("margem_varejo", "margem_atacado", "margem_revenda"):
        assert not P.pode_campo_produto(campo, acao, custo)
        assert not P.pode_campo_produto(campo, acao, margem)
        assert P.pode_campo_produto(campo, acao, ambos)


def test_editar_nao_concede_leitura_e_margem_e_uma_derivacao():
    editar = {P.ALTERAR_CUSTO}.__contains__
    ver = {P.VER_CUSTO, P.VER_MARGEM}.__contains__
    tudo = {P.VER_CUSTO, P.VER_MARGEM, P.ALTERAR_CUSTO}.__contains__
    assert P.pode_campo_produto("valor_compra", "alterar", editar)
    assert not P.pode_campo_produto("valor_compra", "ler", editar)
    assert not P.pode_campo_produto("valor_compra", "alterar", ver)
    assert not P.pode_campo_produto("margem_varejo", "alterar", editar)
    assert not P.pode_campo_produto("margem_varejo", "alterar", ver)
    assert P.pode_campo_produto("margem_varejo", "alterar", tudo)
    assert not P.pode_campo_produto("custo_varejo", "alterar", tudo)


def test_projecao_nao_muda_snapshot_de_negocio_e_falha_fechada():
    linha = {"id": "ficticio", "nome": "Produto", "preco_base": Decimal("15"),
             "valor_compra": Decimal("10"), "margem_varejo": Decimal("50"),
             "x_indice": Decimal("10"), "novo_campo": Decimal("10")}
    snapshot = dict(linha)
    assert P.projetar_produto(linha, set().__contains__, customizados=frozenset()) == {
        "id": "ficticio", "nome": "Produto", "preco_base": Decimal("15")}
    ambos = {P.VER_CUSTO, P.VER_MARGEM}.__contains__
    assert set(P.projetar_produto(linha, ambos, customizados=frozenset())) == set(linha) - {"x_indice", "novo_campo"}
    assert linha == snapshot
    assert P.projetar_produto({"categoria_id": {"valor_compra": Decimal("10")}},
                             ambos, customizados=frozenset()) == {}
    assert P.projetar_produto({"nome": "x"}, ambos, customizados=frozenset({"nome"})) == {}
    assert not P.pode_campo_produto("preco_base", "ler", ambos, customizado=True)
    assert not P.pode_campo_produto("novo_campo", "ler", ambos)
    assert not P.pode_campo_produto("preco_base", "acao_desconhecida", ambos)


def test_todos_dependentes_do_calculo_nativo_foram_classificados():
    from mooduo.addons.mooduo_catalogo.campos import CUSTO_DEPENDS
    from mooduo.orm.catalogo_operacoes import POR_CODIGO

    assert all(P.classe_produto(c) is P.Classe.CUSTO for c in CUSTO_DEPENDS)
    assert {P.VER_CUSTO, P.VER_MARGEM, P.ALTERAR_CUSTO} <= set(POR_CODIGO)
