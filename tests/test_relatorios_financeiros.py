"""DRE, balanço, caixa, balancete e razão a partir do plano e dos lançamentos confirmados."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import relatorios as R
from mooduo.orm import Filter


def _valor(doc, nome, classe="total"):
    for ln in doc["linhas"]:
        if ln["nome"] == nome and ln["classe"] == classe:
            return ln["valores"][0]
    raise AssertionError(nome)


def _conta(doc, codigo):
    for ln in doc["linhas"]:
        if ln.get("codigo") == codigo and ln["classe"] == "conta":
            return ln["valores"][0]
    raise AssertionError(codigo)


def test_relatorios_seguem_o_plano_e_ignoram_rascunho(make_env):
    with make_env("A") as env:
        caixa = env["fin.conta"].create({
            "codigo": "1.1.01.001.099", "nome": "CAIXA DO RELATÓRIO", "tipo": "asset_cash",
        })
        receita = F.conta(env, "receita")
        hoje = dt.date.today()
        de, ate = R.periodo(dt.date(hoje.year, 1, 1), hoje)
        # a empresa A pode ter lançamentos gravados por outros testes: o DRE é conferido pela diferença
        dre0 = R.montar_dre(env, de, ate)
        base = {n: _valor(dre0, n) for n in ("Receita operacional bruta", "(−) Deduções da receita",
                                             "Receita operacional líquida", "Resultado do exercício")}
        try:
            receita0 = _conta(dre0, receita.codigo)
        except AssertionError:
            receita0 = D("0.00")
        razao0 = R.montar_razao(env, de, ate, receita.id)                 # a receita pode já ter lançamentos de outros testes
        final0 = razao0["livros"][0]["final"] if razao0["livros"] else D("0.00")
        deducao = env["fin.conta"].create({
            "codigo": "3.2.01.001.099", "nome": "DEVOLUÇÃO DO RELATÓRIO", "tipo": "income",
        })
        venda = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Venda do relatório", "linha_ids": [
            ("create", {"conta_id": caixa.id, "nome": "Entrada no caixa", "debito": D("100.00")}),
            ("create", {"conta_id": receita.id, "nome": "Venda", "credito": D("100.00")}),
        ]})
        F.lancar(env, venda)
        devolucao = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Devolução", "linha_ids": [
            ("create", {"conta_id": deducao.id, "nome": "Devolve", "debito": D("20.00")}),
            ("create", {"conta_id": caixa.id, "nome": "Sai do caixa", "credito": D("20.00")}),
        ]})
        F.lancar(env, devolucao)
        env["fin.movimento"].create({"tipo": "lancamento", "ref": "Rascunho", "linha_ids": [
            ("create", {"conta_id": caixa.id, "nome": "Não entra", "debito": D("50.00")}),
            ("create", {"conta_id": receita.id, "nome": "Não entra", "credito": D("50.00")}),
        ]})

        dre = R.montar_dre(env, de, ate)
        assert _valor(dre, "Receita operacional bruta") - base["Receita operacional bruta"] == D("100.00")
        assert _valor(dre, "(−) Deduções da receita") - base["(−) Deduções da receita"] == D("20.00")
        assert _valor(dre, "Receita operacional líquida") - base["Receita operacional líquida"] == D("80.00")
        assert _valor(dre, "Resultado do exercício") - base["Resultado do exercício"] == D("80.00")
        assert _conta(dre, receita.codigo) - receita0 == D("100.00")

        balanco = R.montar_balanco(env, de, ate)
        assert _valor(balanco, "Ativo") == _valor(balanco, "Total do passivo e do patrimônio líquido")
        assert "Diferença de balanço" not in {ln["nome"] for ln in balanco["linhas"]}
        assert _conta(balanco, caixa.codigo) == D("80.00")

        balancete = R.montar_balancete(env, de, ate)
        totais = [ln for ln in balancete["linhas"] if ln["nome"] == "Total do período"][-1]["valores"]
        assert totais[1] == totais[2]
        linha = next(ln for ln in balancete["linhas"] if ln.get("codigo") == caixa.codigo and ln["classe"] == "conta")
        assert linha["valores"] == [D("0.00"), D("100.00"), D("20.00"), D("80.00")]
        assert any(ln["codigo"] == receita.codigo and ln["grupo"] for ln in balancete["linhas"]
                   if ln["classe"] == "conta") or not env["fin.grupo_conta"].search(
                       Filter.eq("prefixo_inicial", "3.1"), limit=1)

        caixa_livro = R.montar_caixa(env, de, ate)
        livro = next(l for l in caixa_livro["livros"] if l["conta_id"] == caixa.id)
        assert livro["final"] == D("80.00") and len(livro["linhas"]) == 2
        if env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1.1.01.001"), limit=1):
            assert livro["grupo"].startswith("1.1.01")

        # Duas contas do mesmo grupo que se anulam continuam no balanço.
        if not env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1.1.02.001"), limit=1):
            env["fin.grupo_conta"].create({
                "nome": "CLIENTES DO TESTE", "prefixo_inicial": "1.1.02.001", "prefixo_final": "1.1.02.001",
            })
        cliente_a = env["fin.conta"].create({
            "codigo": "1.1.02.001.098", "nome": "CLIENTE A DO RELATÓRIO", "tipo": "asset_receivable",
        })
        cliente_b = env["fin.conta"].create({
            "codigo": "1.1.02.001.099", "nome": "CLIENTE B DO RELATÓRIO", "tipo": "asset_receivable",
        })
        reclass = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Reclassificação", "linha_ids": [
            ("create", {"conta_id": cliente_a.id, "nome": "Entra", "debito": D("30.00")}),
            ("create", {"conta_id": cliente_b.id, "nome": "Sai", "credito": D("30.00")}),
        ]})
        F.lancar(env, reclass)
        balanco2 = R.montar_balanco(env, de, ate)
        assert _conta(balanco2, cliente_a.codigo) == D("30.00")
        assert _conta(balanco2, cliente_b.codigo) == D("-30.00")
        assert _valor(balanco2, "Ativo") == _valor(balanco2, "Total do passivo e do patrimônio líquido")

        razao = R.montar_razao(env, de, ate, receita.id)
        assert len(razao["livros"]) == 1
        assert razao["livros"][0]["final"] - final0 == D("100.00")
        assert any(ln["credito"] == D("100.00") for ln in razao["livros"][0]["linhas"])
        assert razao["conta"]["id"] == receita.id
