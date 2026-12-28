"""SM-43: pagamento e baixa no balcão, dentro da comanda do salão."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_service import balcao as BL
from mooduo.addons.mooduo_service.servico import OsErro
from mooduo.orm import Filter
from tests.test_salao_comissao import _como, _func, _usuario, salao  # noqa: F401
from tests.test_salao_servico import _cli, _tipo


def _comanda(env, preco="100.00"):
    tipo = _tipo(env, preco=D(preco))
    ana = _func(env)
    return env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id, "funcionario_id": ana.id})


def _forma(env, tipo, nome):
    # Other transaction suites may define another active form of the same type.
    # These tests assert the label selected by the operator, so select the exact fixture.
    f = env["pgto.forma"].search(Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("nome", nome)), limit=1)
    if f:
        assert f.tipo == tipo and f.ativo
        return f
    return env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def test_forma_fixture_uses_requested_label(make_env):
    with make_env("A") as env:
        first = _forma(env, "pix", "Pix laboratório A")
        second = _forma(env, "pix", "PIX laboratório B")
        assert first.id != second.id
        assert _forma(env, "pix", "PIX laboratório B").id == second.id


def _caixa_aberto(env, usuario_id):
    return BL.abrir_caixa(env, usuario_id, 50)


def _recepcao(env, login="rec.bal"):
    return _usuario(env, login, "Recepção").id


def test_receber_exige_caixa_aberto(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    pix = _forma(env, "pix", "PIX")
    with pytest.raises(OsErro, match="Abra o caixa"):
        BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U)
    assert env["svc.ordem"].browse([os_.id]).estado == "aberta"


def test_abrir_caixa_cria_o_caixa_do_balcao_e_reaproveita_o_turno(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    assert BL.caixas_para_abrir(env) == []
    s1 = _caixa_aberto(env, U)
    assert s1.estado == "aberta" and s1.fundo_troco == D("50")
    caixa = env["fin.caixa"].browse([s1.caixa_id])
    assert caixa.nome == "Caixa do balcão"
    assert BL.abrir_caixa(env, U, 0).id == s1.id


def test_pagamento_total_lanca_a_fatura_baixa_e_entra_no_caixa(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    sessao = _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "100.00")], U, "k1")
    os_ = env["svc.ordem"].browse([os_.id])
    assert os_.estado == "fechada" and os_.movimento_id
    assert st["total"] == D("100.00") and st["saldo"] == D("0.00") and st["pago"] == D("100.00")
    assert [(p["forma"], p["valor"]) for p in st["pagamentos"]] == [("PIX", D("100.00"))]
    mov = list(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", sessao.id),
                                                             Filter.eq("tipo", "recebimento"))))
    assert len(mov) == 1 and mov[0].valor == D("100.00") and mov[0].forma_id == pix.id
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", os_.movimento_id)))
    assert parcelas and all(p.situacao != "aberta" for p in parcelas)
    assert not BL.pode_receber(env, os_)
    with pytest.raises(OsErro, match="já está paga"):
        BL.receber_no_balcao(env, os_.id, [(pix.id, "10.00")], U)


def test_dividir_em_duas_formas_e_deixar_saldo_em_aberto(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    din = _forma(env, "dinheiro", "Dinheiro")
    st = BL.receber_no_balcao(env, os_.id, [(pix.id, "30.00"), (din.id, "50.00")], U, "k2")
    assert st["pago"] == D("80.00") and st["saldo"] == D("20.00")
    assert sorted((p["forma"], p["valor"]) for p in st["pagamentos"]) == [("Dinheiro", D("50.00")), ("PIX", D("30.00"))]
    assert BL.pode_receber(env, env["svc.ordem"].browse([os_.id]))          # fechada, mas com saldo
    st = BL.receber_no_balcao(env, os_.id, [(din.id, "20.00")], U, "k3")
    assert st["saldo"] == D("0.00") and len(st["pagamentos"]) == 3


def test_valor_acima_do_saldo_e_forma_crediario_sao_recusados(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    cred = _forma(env, "crediario", "Crediário")
    with pytest.raises(OsErro, match="passa do que falta"):
        BL.receber_no_balcao(env, os_.id, [(pix.id, "150.00")], U)
    assert cred.id not in [f.id for f in BL.formas_de_balcao(env)]
    with pytest.raises(OsErro):
        BL.receber_no_balcao(env, os_.id, [(cred.id, "10.00")], U)


def test_clique_duplo_com_a_mesma_chave_nao_recebe_duas_vezes(salao):  # noqa: F811
    env = salao
    U = _recepcao(env)
    os_ = _comanda(env)
    _caixa_aberto(env, U)
    pix = _forma(env, "pix", "PIX")
    BL.receber_no_balcao(env, os_.id, [(pix.id, "40.00")], U, "dup")
    with pytest.raises(OsErro):                         # o saldo diminuiu: o segundo envio não duplica o recebimento
        BL.receber_no_balcao(env, os_.id, [(pix.id, "70.00")], U, "dup")
    movs = env["fin.movimento_caixa"].search_count(Filter.eq("tipo", "recebimento"))
    assert movs == 1


def test_botao_receber_pagamento_no_salao_e_so_no_salao(salao):  # noqa: F811
    import mooduo.web.app  # noqa: F401  (carrega o app antes dos m?dulos web)
    from mooduo.web.servico_web import botoes

    env = salao
    os_ = _comanda(env)
    rotulos = {b["label"]: b for b in botoes(env["svc.ordem"].browse([os_.id]))}
    assert rotulos["Finalizar e cobrar"]["url"] == f"/servicos/{os_.id}/pagamento"
    assert rotulos["Finalizar e cobrar"]["primary"] and "Receber" not in rotulos


def test_profissional_nao_recebe_pagamento_pela_tela(salao):  # noqa: F811
    import mooduo.web.app  # noqa: F401
    from mooduo.web.salao_balcao_web import _so_balcao

    env = salao
    pro = _usuario(env, "pro.pg", "Profissional")
    with pytest.raises(OsErro, match="recepção ou pelo gerente"):
        _so_balcao(_como(env, pro))
    _so_balcao(_como(env, _usuario(env, "rec.pg", "Recepção")))
