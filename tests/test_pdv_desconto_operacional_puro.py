from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_pos_base.desconto_operacional import Desconto, Linha, aumentos, calcular


def pct(v):
    return Desconto("percentual", D(v))


def fixo(v):
    return Desconto("valor", valor=D(v))


def linha(bruto, desc=Desconto()):
    return Linha(D(bruto), desc)


def test_limite_efetivo_e_componente():
    antes = calcular({"a": linha("100", pct("5"))})
    depois = calcular({"a": linha("100", pct("5"))}, pct("10"))
    a = aumentos(antes, depois)
    assert a.exige_permissao
    assert a.componentes == (D("10"),)
    assert a.efetivos == ((D("5"), D("14.5")),)
    assert depois.desconto_total == D("14.50")


def test_reducao_sem_novo_desconto():
    antes = calcular({"a": linha("100", pct("20"))}, pct("10"))
    depois = calcular({"a": linha("100", pct("10"))}, pct("5"))
    assert not aumentos(antes, depois).exige_permissao
    assert not aumentos(antes, antes).exige_permissao


def test_fixo_cresce_percentual_ao_reduzir_quantidade_ou_retirar_item():
    antes = calcular({"a": linha("100", fixo("10"))})
    depois = calcular({"a": linha("50", fixo("10"))})
    a = aumentos(antes, depois)
    assert a.exige_permissao and a.efetivos == ((D("10"), D("20")),)
    antes = calcular({"a": linha("100"), "b": linha("100")}, fixo("20"))
    depois = calcular({"a": linha("100")}, fixo("20"))
    assert aumentos(antes, depois).efetivos == ((D("10"), D("20")),)


def test_aumento_de_valor_com_percentual_igual_ou_menor():
    antes = calcular({"a": linha("100", pct("10"))})
    depois = calcular({"a": linha("200", pct("8"))})
    assert aumentos(antes, depois).exige_permissao
    assert aumentos(antes, depois).efetivos == ((D("10"), D("8")),)


def test_nova_linha_com_desconto_do_cupom_e_percentual_vazio():
    antes = calcular({"a": linha("100")}, pct("10"))
    depois = calcular({"a": linha("100"), "b": linha("100")}, pct("10"))
    assert aumentos(antes, depois).efetivos == ((D("0"), D("10")),)
    assert aumentos(calcular({}), calcular({}, pct("5"))).exige_permissao


def test_remocao_simples_nao_concede_desconto():
    antes = calcular({"a": linha("100", pct("10")), "b": linha("100")})
    depois = calcular({"b": linha("100")})
    assert not aumentos(antes, depois).exige_permissao


def test_pct_pequeno_que_arredonda_zero_ainda_exige_permissao():
    antes = calcular({"a": linha("0.01")})
    depois = calcular({"a": linha("0.01", pct("1"))})
    assert depois.desconto_total == D("0")
    assert aumentos(antes, depois).exige_permissao


@pytest.mark.parametrize("desconto", [pct("101"), pct("-1"), fixo("101"), fixo("-1"), pct("NaN")])
def test_rejeita_desconto_invalido(desconto):
    with pytest.raises(ValueError):
        calcular({"a": linha("100", desconto)})


def test_cupom_nao_reautoriza_componente_do_item_que_nao_aumentou():
    antes = calcular({"a": linha("100", pct("30"))})
    depois = calcular({"a": linha("100", pct("30"))}, pct("5"))
    a = aumentos(antes, depois)
    assert a.componentes == (D("5"),)
    assert a.efetivos == ((D("30"), D("33.5")),)
