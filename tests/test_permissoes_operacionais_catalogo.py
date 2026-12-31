"""Contrato do catálogo e filtragem de módulos, sem habilitar a política."""
from mooduo.orm.catalogo_operacoes import (
    CONECTADAS_NO_LAB,
    OPERACOES,
    POR_CODIGO,
    disponiveis,
)


def test_catalogo_identificadores_distintos_e_ajuda():
    assert len(OPERACOES) == len(POR_CODIGO) == 132
    assert all(op.modulo.startswith("mooduo_") and op.rotulo and op.ajuda for op in OPERACOES)
    assert CONECTADAS_NO_LAB <= set(POR_CODIGO)
    assert "financeiro.renomear_diario" not in CONECTADAS_NO_LAB
    assert "financeiro.editar_observacao_conta" not in CONECTADAS_NO_LAB


def test_so_modulo_instalado_e_ativo():
    ops = disponiveis({"mooduo_pos_retail", "mooduo_catalogo", "mooduo_ponto"},
                      {"mooduo_ponto"})
    assert {op.modulo for op in ops} == {"mooduo_pos_retail", "mooduo_catalogo"}
    assert "catalogo.ver_custo" in {op.codigo for op in ops}
    assert "pdv.retirar_item" in {op.codigo for op in ops}
    assert not disponiveis(set())
    assert not disponiveis({"mooduo_pos_retail"}, {"mooduo_pos_retail"})


def test_catalogo_nao_confunde_previsto_com_implementado():
    ops = disponiveis({"mooduo_pos_retail", "mooduo_catalogo"}, conectadas=True)
    assert {op.codigo for op in ops} == CONECTADAS_NO_LAB


def test_ajuste_regra_contabil_ainda_nao_disponivel_como_direito_conectado():
    codigo = "financeiro.ajustar_regra_contabil"
    assert POR_CODIGO[codigo].modulo == "mooduo_financeiro"
    assert codigo in {op.codigo for op in disponiveis({"mooduo_financeiro"})}
    assert codigo not in {op.codigo for op in disponiveis({"mooduo_financeiro"}, conectadas=True)}
    assert codigo not in {op.codigo for op in disponiveis({"mooduo_financeiro"}, {"mooduo_financeiro"})}


def test_estorno_servico_em_revisao_nao_oferecido_como_conectado():
    codigo = "servicos.estornar"
    assert POR_CODIGO[codigo].modulo == "mooduo_service"
    assert codigo not in CONECTADAS_NO_LAB
    assert codigo not in {op.codigo for op in disponiveis({"mooduo_service"}, conectadas=True)}
