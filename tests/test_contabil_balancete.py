"""Etapa 13a do plano contábil (O5, E5): balancete com zeragem do resultado, D/C e compensação. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import assert_balancete_fecha, assert_partidas_fecham

RECEITA, OUTRA = "3.1.01.001.001", "1.1.02.005.002"


def _lancar(env, data, *partidas):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": conta.id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for conta, d, c in partidas]})
    return F.lancar(env, mov)


def _linha(doc, codigo=None, nome=None):
    return next((ln for ln in doc["linhas"] if (codigo and ln["codigo"] == codigo and ln["classe"] == "conta")
                 or (nome and ln["nome"] == nome)), None)


def _gravar_exercicio(env, company_id, valor):
    env.conn.execute("DELETE FROM settings_value WHERE key='financeiro.exercicio_inicio' AND company_id=%s",
                     (company_id,))
    env["settings.value"].create({"key": "financeiro.exercicio_inicio", "company_id": company_id, "value": valor})


def test_resultado_zera_no_exercicio_e_vai_para_a_sintetica(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, RECEITA)
        _lancar(env, dt.date(2026, 5, 10), (banco, "10000", "0"), (receita, "0", "10000"))
        dez = REL.montar_balancete(env, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
        jan = REL.montar_balancete(env, dt.date(2027, 1, 1), dt.date(2027, 1, 31))                   # (a)
        assert _linha(jan, RECEITA) is None                        # anterior zero e sem movimento: não aparece
        sint = _linha(jan, nome=REL.SINTETICA_RESULTADO)
        assert sint and abs(sint["valores"][0]) >= D("10000.00") and sint["ind"][0] == "C"
        assert_balancete_fecha(jan)                                                                    # (b)
        assert_balancete_fecha(dez)
        ln = _linha(dez, RECEITA)                                                                      # (d)
        assert ln["valores"][0] <= D("-10000.00") and ln["ind"][0] == "C"
        assert_partidas_fecham(env)


def test_compensacao_em_quadro_e_lado_real(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        outra = R.conta_por_codigo(env, OUTRA)
        banco = F.conta(env, "banco")
        _lancar(env, dt.date(2026, 7, 1), (R.conta_por_codigo(env, "1.5.01.001.001"), "300", "0"),
                (R.conta_por_codigo(env, "2.6.01.001.001"), "0", "300"))
        _lancar(env, dt.date(2026, 7, 2), (banco, "50", "0"), (outra, "0", "50"))
        doc = REL.montar_balancete(env, dt.date(2026, 7, 1), dt.date(2026, 7, 31))
        comp = [ln for ln in doc["linhas"] if ln.get("quadro") == "compensacao"]                    # (c)
        assert comp and any(ln.get("codigo") == "1.5.01.001.001" for ln in comp)
        assert not any(ln.get("codigo") == "1.5.01.001.001" for ln in doc["linhas"] if not ln.get("quadro"))
        ln = _linha(doc, OUTRA)                                                                        # (f)
        if ln["valores"][3] < 0:
            assert ln["ind"][1] == "C"
        assert_balancete_fecha(doc)


def test_exercicio_de_abril_lido_da_matriz(make_env, companies):
    with make_env("A", allowed="AB") as env:                                                         # (e)
        plano_padrao.aplicar(env)
        a, b = companies["A"], companies["B"]
        env.conn.execute("UPDATE core_company SET parent_id=%s WHERE id=%s", (a, b))
        _gravar_exercicio(env, a, "04-01")
        assert REL.inicio_exercicio(env, dt.date(2026, 4, 15)) == dt.date(2026, 4, 1)
        assert REL.inicio_exercicio(env, dt.date(2026, 3, 31)) == dt.date(2025, 4, 1)
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, RECEITA)
        _lancar(env, dt.date(2026, 3, 20), (banco, "700", "0"), (receita, "0", "700"))
        abr = REL.montar_balancete(env, dt.date(2026, 4, 1), dt.date(2026, 4, 30))
        assert _linha(abr, RECEITA) is None and _linha(abr, nome=REL.SINTETICA_RESULTADO)
        assert_balancete_fecha(abr)
        filial = env.with_company(b)
        assert REL.exercicio_inicio(filial) == "04-01"
        assert REL.inicio_exercicio(filial, dt.date(2026, 4, 2)) == dt.date(2026, 4, 1)


def test_tela_e_pdf_mostram_dc(make_env):
    from types import SimpleNamespace

    from tests.test_qa_relatorios_web import W

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, RECEITA)
        _lancar(env, dt.date(2026, 8, 1), (banco, "120", "0"), (receita, "0", "120"))
        doc = W._visual(REL.montar_balancete(env, dt.date(2026, 8, 1), dt.date(2026, 8, 31)))
        tela = W.templates.env.from_string('{% import "_fin_folha.html" as folha with context %}'
                                           '{{ folha.arvore(doc, f, "EXEMPLO") }}').render(
            doc=doc, f=SimpleNamespace(rascunho=False, diarios=[]))
        assert 'class="fin-dc">C<' in tela and 'class="fin-dc">D<' in tela
        pdf = W.templates.get_template("financeiro_relatorio_pdf.html").render(
            doc=doc, cor="#336699", tinta="#ffffff", empresa="EXEMPLO")
        assert "120,00 C" in pdf
