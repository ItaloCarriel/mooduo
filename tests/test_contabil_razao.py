"""Etapa 14 do plano contábil (O4): Razão com saldo positivo e indicador D/C pelo lado real. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import assert_partidas_fecham

DE, ATE = dt.date(2026, 1, 1), dt.date(2026, 12, 31)


def _lancar(env, data, *partidas):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": conta.id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for conta, d, c in partidas]})
    return F.lancar(env, mov)


def _livro(env, conta):
    return REL.montar_razao(env, DE, ATE, conta.id)["livros"][0]


def test_indicador_pelo_lado_real_do_saldo(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        devolucao = R.conta_por_codigo(env, "3.2.01.001.001")
        receita = R.conta_por_codigo(env, "3.1.01.001.001")
        _lancar(env, dt.date(2026, 4, 1), (devolucao, "200", "0"), (banco, "0", "200"))
        lv = _livro(env, devolucao)                                                                     # (a)
        assert (lv["final_dc"], lv["final_ind"]) == (D("200.00"), "D") and lv["final_dc"] > 0
        assert all(ln["saldo_dc"] >= 0 and ln["saldo_ind"] in ("D", "C") for ln in lv["linhas"])
        _lancar(env, dt.date(2026, 4, 2), (banco, "900", "0"), (receita, "0", "900"))
        assert _livro(env, receita)["final_ind"] == "C"                                                 # (b)
        _lancar(env, dt.date(2026, 4, 3), (banco, "200", "0"), (devolucao, "0", "200"))
        zerada = _livro(env, devolucao)                                                                # (c)
        assert zerada["final_dc"] == D("0.00")
        assert zerada["final_ind"] == ("D" if zerada["natureza"] == "devedora" else "C")
        assert REL.indicador_dc(D("0"), "credora") == (D("0"), "C")
        assert REL.indicador_dc(D("-5"), "devedora") == (D("5"), "C")
        assert_partidas_fecham(env)                                                                     # (e)


def test_razao_igual_ao_balancete(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        outra = R.conta_por_codigo(env, "1.1.02.005.002")
        _lancar(env, dt.date(2026, 2, 1), (banco, "300", "0"), (outra, "0", "300"))
        _lancar(env, dt.date(2026, 3, 1), (outra, "100", "0"), (banco, "0", "100"))
        balancete = {ln["codigo"]: ln["valores"][3] for ln in REL.montar_balancete(env, DE, ATE)["linhas"]
                     if ln["classe"] == "conta"}
        razao = REL.montar_razao(env, DE, ATE)["livros"]
        assert razao
        for lv in razao:                                                                                # (d)
            atual = balancete.get(lv["codigo"], D("0.00"))   # saldo do balancete: positivo devedor, negativo credor
            lado = "D" if atual > 0 else "C" if atual < 0 else ("D" if lv["natureza"] == "devedora" else "C")
            assert (lv["final_dc"], lv["final_ind"]) == (abs(atual), lado), lv["codigo"]
