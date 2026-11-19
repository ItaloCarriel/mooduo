"""DRE: estrutura da Lei 6.404/76, comparação de períodos, mês a mês, % da receita, rascunho e diário."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import dre as DRE
from mooduo.addons.mooduo_financeiro import relatorios as R

MAR = dt.date(2020, 3, 10)
FEV = dt.date(2020, 2, 10)


def _linha(doc, nome, classe="total"):
    for ln in doc["linhas"]:
        if ln["nome"] == nome and ln["classe"] == classe:
            return ln
    raise AssertionError(nome)


def _v(doc, nome, k=0):
    return _linha(doc, nome)["valores"][k]


def _contas(env):
    def c(codigo, nome, tipo):
        return env["fin.conta"].create({"codigo": codigo, "nome": nome, "tipo": tipo})

    return {
        "caixa": c("1.1.01.001.901", "CAIXA DRE", "asset_cash"),
        "venda": c("3.1.01.001.901", "VENDA DRE", "income"),
        "devol": c("3.2.01.001.901", "DEVOLUÇÃO DRE", "income"),
        "cmv": c("4.1.01.001.901", "CMV DRE", "expense_direct_cost"),
        "adm": c("5.1.01.001.901", "ADMINISTRATIVA DRE", "expense"),
        "rfin": c("3.4.01.001.901", "JUROS ATIVOS DRE", "income"),
        "dfin": c("5.1.04.001.901", "JUROS PASSIVOS DRE", "expense"),
        "ir": c("5.1.03.001.006", "IRPJ DRE", "expense"),
        "solta": c("5.9.01.001.901", "DESPESA SEM BLOCO DRE", "expense"),
    }


def _lanca(env, data, debito, credito, valor, diario=None, rascunho=False):
    mov = env["fin.movimento"].create({
        "tipo": "lancamento", "data": data, "ref": "DRE", **({"diario_id": diario.id} if diario else {}),
        "linha_ids": [("create", {"conta_id": debito.id, "nome": "D", "debito": D(valor)}),
                      ("create", {"conta_id": credito.id, "nome": "C", "credito": D(valor)})]})
    return mov if rascunho else F.lancar(env, mov)


def test_dre_na_ordem_da_lei_com_subtotais_e_resultado_que_fecha(make_env):
    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")        # receita bruta
        _lanca(env, MAR, c["devol"], c["caixa"], "100")         # dedução
        _lanca(env, MAR, c["cmv"], c["caixa"], "400")           # custo
        _lanca(env, MAR, c["adm"], c["caixa"], "150")           # despesa operacional
        _lanca(env, MAR, c["caixa"], c["rfin"], "30")           # receita financeira
        _lanca(env, MAR, c["dfin"], c["caixa"], "10")           # despesa financeira
        _lanca(env, MAR, c["ir"], c["caixa"], "50")             # IRPJ (sai das despesas tributárias)
        _lanca(env, MAR, c["solta"], c["caixa"], "20")          # conta de resultado fora dos blocos
        doc = R.montar_dre(env, dt.date(2020, 3, 1), dt.date(2020, 3, 31))
        assert _v(doc, "Receita operacional bruta") == D("1000.00")
        assert _v(doc, "(−) Deduções da receita") == D("100.00")
        assert _v(doc, "Receita operacional líquida") == D("900.00")
        assert _v(doc, "Lucro bruto") == D("500.00")                                    # 900 − 400
        assert _v(doc, "(−) Despesas operacionais") == D("150.00")
        assert _v(doc, "Resultado operacional antes do resultado financeiro") == D("350.00")
        assert _v(doc, "Resultado financeiro") == D("20.00")                            # 30 − 10
        assert _v(doc, "Outras contas de resultado") == D("-20.00")                     # despesa sem bloco reduz o resultado
        assert _v(doc, "Resultado antes do IRPJ e da CSLL") == D("350.00")              # 350 + 20 − 20
        assert _v(doc, "(−) IRPJ e CSLL") == D("50.00")
        assert _v(doc, "Resultado do exercício") == D("300.00")
        # o resultado confere com receitas menos despesas do razão
        assert _v(doc, "Resultado do exercício") == D("1000") + D("30") - D("100") - D("400") - D("150") - D("10") - D("50") - D("20")


def test_percentual_da_receita_liquida_e_ocultar_blocos_zerados(make_env):
    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")
        _lanca(env, MAR, c["cmv"], c["caixa"], "250")
        doc = R.montar_dre(env, dt.date(2020, 3, 1), dt.date(2020, 3, 31))
        assert doc["av"] is True
        assert _linha(doc, "Receita operacional líquida")["avs"] == [D("100.0")]
        assert _linha(doc, "(−) Custo das mercadorias e dos serviços")["avs"] == [D("25.0")]
        nomes = {ln["nome"] for ln in doc["linhas"]}
        assert "(+) Receitas financeiras" not in nomes and "(−) IRPJ e CSLL" not in nomes       # sem valor, não aparece
        assert "Resultado antes do IRPJ e da CSLL" not in nomes                                 # igual ao operacional
        sem = R.montar_dre(env, dt.date(2020, 3, 1), dt.date(2020, 3, 31), av=False)
        assert "avs" not in sem["linhas"][0]


def test_comparacao_com_periodo_anterior_e_variacao(make_env):
    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, FEV, c["caixa"], c["venda"], "800")
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")
        doc = R.montar_dre(env, dt.date(2020, 3, 1), dt.date(2020, 3, 31), comparar="anterior")
        assert doc["colunas"] == ("mar/2020", "fev/2020")                                  # março volta um mês inteiro
        linha = _linha(doc, "Receita operacional bruta")
        assert linha["valores"] == [D("1000.00"), D("800.00")]
        assert linha["var"] == D("200.00") and linha["var_pct"] == D("25.0")
        assert _linha(doc, "Resultado do exercício")["var"] == D("200.00")
        zero = R.montar_dre(env, dt.date(2020, 4, 1), dt.date(2020, 4, 30), comparar="anterior")
        assert _linha(zero, "Receita operacional bruta")["var_pct"] == D("-100.0")          # de 1000 para 0
        sem_base = R.montar_dre(env, dt.date(2020, 2, 1), dt.date(2020, 2, 29), comparar="anterior")
        assert _linha(sem_base, "Receita operacional bruta")["var_pct"] is None              # base zero: sem percentual


def test_mes_a_mes_fecha_com_o_periodo_inteiro(make_env):
    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, dt.date(2020, 1, 15), c["caixa"], c["venda"], "300")
        _lanca(env, FEV, c["caixa"], c["venda"], "800")
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")
        _lanca(env, MAR, c["adm"], c["caixa"], "200")
        mensal = R.montar_dre(env, dt.date(2020, 1, 1), dt.date(2020, 3, 31), comparar="mensal")
        assert mensal["colunas"] == ("jan/2020", "fev/2020", "mar/2020", "Total")
        assert _linha(mensal, "Receita operacional bruta")["valores"] == [D("300.00"), D("800.00"), D("1000.00"), D("2100.00")]
        inteiro = R.montar_dre(env, dt.date(2020, 1, 1), dt.date(2020, 3, 31))
        assert _v(mensal, "Resultado do exercício", 3) == _v(inteiro, "Resultado do exercício") == D("1900.00")
        assert mensal["av"] is False                                                        # mês a mês não mostra %


def test_rascunho_e_diario_so_entram_se_pedidos(make_env):
    with make_env("A") as env:
        c = _contas(env)
        banco = F.diarios_de_pagamento(env)[0]
        caixa_d = env["fin.diario"].create({"tipo": "caixa", "codigo": "CXD", "nome": "Caixa DRE"})
        _lanca(env, MAR, c["caixa"], c["venda"], "1000", diario=banco)
        _lanca(env, MAR, c["caixa"], c["venda"], "200", diario=caixa_d)
        _lanca(env, MAR, c["caixa"], c["venda"], "50", rascunho=True)
        de, ate = dt.date(2020, 3, 1), dt.date(2020, 3, 31)
        assert _v(R.montar_dre(env, de, ate), "Receita operacional bruta") == D("1200.00")              # rascunho fora
        assert _v(R.montar_dre(env, de, ate, rascunho=True), "Receita operacional bruta") == D("1250.00")
        so_banco = R.montar_dre(env, de, ate, diarios=[banco.id])
        assert _v(so_banco, "Receita operacional bruta") == D("1000.00")
        # os demais relatórios aceitam os mesmos filtros
        balancete = R.montar_balancete(env, de, ate, diarios=[caixa_d.id])
        cx = next(ln for ln in balancete["linhas"] if ln.get("codigo") == c["caixa"].codigo and ln["classe"] == "conta")
        assert cx["valores"][1] == D("200.00")


def test_detalhe_esconde_linhas_e_cada_conta_tem_pai(make_env):
    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")
        de, ate = dt.date(2020, 3, 1), dt.date(2020, 3, 31)
        resumo = R.montar_dre(env, de, ate, detalhe="resumo")
        assert all(ln["oculto"] for ln in resumo["linhas"] if ln["nivel"] > 0)
        contas = R.montar_dre(env, de, ate, detalhe="contas")
        assert not any(ln["oculto"] for ln in contas["linhas"])
        ids = {ln["id"] for ln in contas["linhas"]}
        assert all(ln["pai"] in ids for ln in contas["linhas"] if ln["pai"])                 # a árvore não tem órfão


@pytest.mark.parametrize("de,ate,esperado", [
    (dt.date(2020, 3, 1), dt.date(2020, 3, 31), (dt.date(2020, 2, 1), dt.date(2020, 2, 29))),       # mês inteiro
    (dt.date(2020, 1, 1), dt.date(2020, 3, 31), (dt.date(2019, 10, 1), dt.date(2019, 12, 31))),     # trimestre inteiro
    (dt.date(2020, 1, 1), dt.date(2020, 12, 31), (dt.date(2019, 1, 1), dt.date(2019, 12, 31))),     # ano inteiro
    (dt.date(2020, 3, 5), dt.date(2020, 3, 14), (dt.date(2020, 2, 24), dt.date(2020, 3, 4))),       # 10 dias seguidos
])
def test_periodo_anterior(de, ate, esperado):
    assert DRE.periodo_anterior(de, ate) == esperado


def test_mesmo_periodo_do_ano_anterior_e_atalhos():
    assert DRE.mesmo_periodo_ano_anterior(dt.date(2020, 2, 1), dt.date(2020, 2, 29)) == (dt.date(2019, 2, 1), dt.date(2019, 2, 28))
    assert DRE.mesmo_periodo_ano_anterior(dt.date(2020, 3, 5), dt.date(2020, 3, 14)) == (dt.date(2019, 3, 5), dt.date(2019, 3, 14))
    hoje = dt.date(2026, 11, 19)
    assert R.periodo_por_atalho("mes", hoje) == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    assert R.periodo_por_atalho("mes_anterior", hoje) == (dt.date(2026, 10, 1), dt.date(2026, 10, 31))
    assert R.periodo_por_atalho("trimestre", hoje) == (dt.date(2026, 10, 1), dt.date(2026, 12, 31))
    assert R.periodo_por_atalho("trimestre_anterior", hoje) == (dt.date(2026, 7, 1), dt.date(2026, 9, 30))
    assert R.periodo_por_atalho("ano_anterior", hoje) == (dt.date(2025, 1, 1), dt.date(2025, 12, 31))
    assert R.periodo_por_atalho("ano_hoje", hoje) == (dt.date(2026, 1, 1), hoje)
    assert R.periodo_por_atalho("mes_anterior", dt.date(2026, 1, 20)) == (dt.date(2025, 12, 1), dt.date(2025, 12, 31))
    assert R.periodo_por_atalho("personalizado", hoje) is None


def test_valor_clicado_fecha_com_os_itens_de_diario(make_env):
    """O valor do relatório abre os itens de diário e a soma deles é o próprio valor (por coluna, conta e grupo)."""
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas, por causa da importação circular)
    from mooduo.web.records import _dominio_do_recorte

    def soma(env, contas, de, ate, rascunho=False, natureza="credora"):
        dom = _dominio_do_recorte({"contas": contas, "de": de, "ate": ate, "rascunho": rascunho, "diarios": []})
        itens = env["fin.movimento_linha"].search(dom, limit=1000)
        return sum((i.credito - i.debito if natureza == "credora" else i.debito - i.credito for i in itens), D("0"))

    with make_env("A") as env:
        c = _contas(env)
        _lanca(env, FEV, c["caixa"], c["venda"], "800")
        _lanca(env, MAR, c["caixa"], c["venda"], "1000")
        _lanca(env, MAR, c["adm"], c["caixa"], "150")
        _lanca(env, MAR, c["caixa"], c["venda"], "50", rascunho=True)
        de, ate = dt.date(2020, 3, 1), dt.date(2020, 3, 31)
        doc = R.montar_dre(env, de, ate, comparar="anterior")
        receita = _linha(doc, "Receita operacional bruta")
        assert receita["contas"] == [c["venda"].id]
        for k, (j_de, j_ate) in enumerate(doc["janelas"]):                       # uma janela por coluna
            assert soma(env, receita["contas"], j_de, j_ate) == receita["valores"][k]
        despesa = _linha(doc, "(−) Despesas operacionais")
        assert soma(env, despesa["contas"], de, ate, natureza="devedora") == despesa["valores"][0] == D("150.00")
        # com rascunho, o relatório e a lista continuam iguais
        com = R.montar_dre(env, de, ate, rascunho=True)
        assert soma(env, receita["contas"], de, ate, rascunho=True) == _linha(com, "Receita operacional bruta")["valores"][0] == D("1050.00")
        # balanço: saldo acumulado até a data (sem data inicial)
        balanco = R.montar_balanco(env, de, ate)
        assert balanco["janelas"] == [(None, ate)]
        caixa = next(ln for ln in balanco["linhas"] if ln.get("conta_id") == c["caixa"].id)
        assert soma(env, caixa["contas"], None, ate, natureza="devedora") == caixa["valores"][0]
        # o balancete tem uma janela por coluna: anterior, débito, crédito e saldo
        balancete = R.montar_balancete(env, de, ate)
        assert balancete["janelas"][0] == (None, dt.date(2020, 2, 29)) and balancete["janelas"][3] == (None, ate)
