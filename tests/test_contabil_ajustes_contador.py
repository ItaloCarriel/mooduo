"""Ajustes do parecer do Contador sobre as Etapas 4, 13a e o exercício (validacao-etapas-4-11a-13a.md, seções 1 a 3
e 6.4). Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
import logging
from argparse import Namespace
from decimal import Decimal as D
from types import SimpleNamespace

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import diagnostico as G
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import assert_balanco_fecha, assert_balancete_fecha, rodar_sql
from tests.test_contabil_e3_imobilizado import MIG, _estado_antigo

RECEITA, CAPITAL = "3.1.01.001.001", "2.5.01.001.001"


def _lancar(env, data, *partidas):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": conta.id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for conta, d, c in partidas]})
    return F.lancar(env, mov)


def _gravar_exercicio(env, company_id, valor):
    env.conn.execute("DELETE FROM settings_value WHERE key='financeiro.exercicio_inicio' AND company_id=%s",
                     (company_id,))
    env["settings.value"].create({"key": "financeiro.exercicio_inicio", "company_id": company_id, "value": valor})


def _por_nome(doc, nome):
    return next((ln for ln in doc["linhas"] if ln["nome"] == nome), None)


def _render(doc):
    from tests.test_qa_relatorios_web import W

    doc = W._visual(doc)
    tela = W.templates.env.from_string('{% import "_fin_folha.html" as folha with context %}'
                                       '{{ folha.arvore(doc, f, "EXEMPLO") }}').render(
        doc=doc, f=SimpleNamespace(rascunho=False, diarios=[]))
    pdf = W.templates.get_template("financeiro_relatorio_pdf.html").render(
        doc=doc, cor="#336699", tinta="#ffffff", empresa="EXEMPLO")
    return doc, tela, pdf


def _base_dois_exercicios(env):
    """Capital 1.000; receita de 10.000 em 2001 (exercício anterior) e de 500 em fev/2002 (corrente).

    Anos antigos de propósito: na suíte inteira, outros testes deixam lançamentos gravados (com commit) na Empresa A
    em 2026; nenhum relatório até 2002 os enxerga."""
    plano_padrao.aplicar(env)
    banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, RECEITA)
    _lancar(env, dt.date(2001, 1, 5), (banco, "1000", "0"), (R.conta_por_codigo(env, CAPITAL), "0", "1000"))
    _lancar(env, dt.date(2001, 5, 10), (banco, "10000", "0"), (receita, "0", "10000"))
    _lancar(env, dt.date(2002, 2, 3), (banco, "500", "0"), (receita, "0", "500"))
    return banco, receita


# ---------------------------------------------------------------- 1. nota de reclassificação (CPC 26 §41 a, b, c)

def test_nota_de_reclassificacao_com_natureza_valores_e_motivo(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        _lancar(env, dt.date(2025, 6, 1), (R.conta_por_codigo(env, "1.2.01.003.001"), "8000", "0"), (banco, "0", "8000"))
        _lancar(env, dt.date(2025, 12, 31), (R.conta_por_codigo(env, "5.1.01.001.051"), "800", "0"),
                (R.conta_por_codigo(env, "1.2.1.004.001"), "0", "800"))
        _estado_antigo(env)
        rodar_sql(env.conn, MIG)
        doc = REL.montar_balanco(env, dt.date(2025, 1, 1), dt.date(2025, 12, 31))
        nota = doc["nota_reclassificacao"]
        assert "a partir de" not in nota                                        # a data é a da migração, não contábil
        assert "Natureza:" in nota and "Motivo:" in nota and "art. 178" in nota
        assert "na posição de 31/12/2025" in nota
        assert "Imobilizado R$ 8.000,00" in nota and "Depreciação acumulada R$ 800,00" in nota and "R$ -800,00" not in nota
        assert "Intangível, líquido da amortização, R$ 0,00" in nota
        aplicada = env.conn.execute("SELECT valor_novo FROM fin_mig_0006_bkp WHERE tabela='nota'").fetchone()[0]
        assert f"inclusive os anteriores a {dt.date.fromisoformat(aplicada):%d/%m/%Y}" in nota
        _doc, tela, pdf = _render(doc)
        assert "Imobilizado R$ 8.000,00" in tela and "Imobilizado R$ 8.000,00" in pdf


# ---------------------------------------------------------------- 2. linha sintética junto do PL, no balancete

def test_sintetica_fica_no_grupo_do_pl_e_soma_no_total_dele(make_env):
    with make_env("A") as env:
        _base_dois_exercicios(env)
        doc = REL.montar_balancete(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))
        linhas = doc["linhas"]
        i = next(k for k, ln in enumerate(linhas) if ln["nome"] == REL.SINTETICA_RESULTADO)
        sint = linhas[i]
        pl = next(ln for ln in linhas if ln["classe"] == "grupo" and ln["codigo"] == "2.5")
        assert sint["nivel"] == pl["nivel"] + 1
        assert sint["valores"] == [D("-10000.00"), D("0.00"), D("0.00"), D("-10000.00")] and sint["ind"] == ["C", "C"]
        # logo depois da última linha da árvore do PL: a seguinte já não é filha de 2.5
        depois = linhas[i + 1]
        assert not (depois.get("codigo") or "").startswith("2.5") or depois["classe"] == "total"
        assert all(ln["codigo"].startswith("2.5") for ln in linhas[linhas.index(pl) + 1:i] if ln["codigo"])
        assert pl["valores"][0] == D("-11000.00") and pl["ind"][0] == "C"     # capital 1.000 + 10.000 não encerrado
        assert "Ajustes de exercícios anteriores" in doc["nota"] and "CPC 23" in doc["nota"]
        assert_balancete_fecha(doc)
        visual, _tela, _pdf = _render(doc)
        por_id = {ln["id"]: ln for ln in visual["linhas"]}
        vs = next(ln for ln in visual["linhas"] if ln["nome"] == REL.SINTETICA_RESULTADO)
        assert por_id[vs["pai"]]["codigo"] == "2.5"


# ---------------------------------------------------------------- 3. Balanço com as duas linhas do resultado

def test_balanco_separa_resultado_anterior_e_corrente(make_env):
    with make_env("A") as env:
        _base_dois_exercicios(env)
        doc = REL.montar_balanco(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))
        nomes = [ln["nome"] for ln in doc["linhas"]]
        assert "Resultado nas contas de receita, custo e despesa" not in nomes
        assert _por_nome(doc, REL.SINTETICA_RESULTADO)["valores"] == [D("10000.00")]
        assert _por_nome(doc, REL.RESULTADO_CORRENTE)["valores"] == [D("500.00")]
        assert _por_nome(doc, "Total do patrimônio líquido")["valores"] == [D("11500.00")]
        assert nomes.index(REL.SINTETICA_RESULTADO) < nomes.index("Total do patrimônio líquido")
        assert doc["exercicio_inicio"] == dt.date(2002, 1, 1)
        assert_balanco_fecha(doc)
        balancete = REL.montar_balancete(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))
        assert -_por_nome(balancete, REL.SINTETICA_RESULTADO)["valores"][3] == D("10000.00")    # mesma regra de ini
        visual, tela, pdf = _render(doc)
        assert REL.SINTETICA_RESULTADO in tela and REL.RESULTADO_CORRENTE in pdf
        pl = [ln for ln in visual["linhas"] if ln["nome"] in (REL.SINTETICA_RESULTADO, REL.RESULTADO_CORRENTE)]
        assert len(pl) == 2 and all(ln["pai"] == "b:pl" for ln in pl)


def test_balanco_com_exercicio_de_abril(make_env):
    with make_env("A") as env:
        _base_dois_exercicios(env)
        _gravar_exercicio(env, env.company_id, "04-01")
        doc = REL.montar_balanco(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))     # exercício 01/04/2001–31/03/2002
        assert doc["exercicio_inicio"] == dt.date(2001, 4, 1)
        assert _por_nome(doc, REL.SINTETICA_RESULTADO)["valores"] == [D("0.00")]
        assert _por_nome(doc, REL.RESULTADO_CORRENTE)["valores"] == [D("10500.00")]
        assert_balanco_fecha(doc)


# ---------------------------------------------------------------- 4. totais dos saldos e Razão sem zeragem

def test_balancete_mostra_totais_dos_saldos_na_tela_e_no_pdf(make_env):
    with make_env("A") as env:
        _base_dois_exercicios(env)
        doc = REL.montar_balancete(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))
        deb, cred = _por_nome(doc, "Total dos saldos devedores"), _por_nome(doc, "Total dos saldos credores")
        assert deb["valores"][0] == cred["valores"][0] == D("11000.00")
        assert deb["valores"][3] == cred["valores"][3] == D("11500.00")
        assert deb["ind"] == ["D", "D"] and cred["ind"] == ["C", "C"]
        visual, tela, pdf = _render(doc)
        assert len({ln["id"] for ln in visual["linhas"]}) == len(visual["linhas"]), "ids únicos"
        assert "Total dos saldos devedores" in tela and "Total dos saldos credores" in tela
        assert "11.500,00 D" in pdf and "11.500,00 C" in pdf
        assert "devem ser iguais" in doc["nota"]


def test_razao_nao_zera_as_contas_de_resultado(make_env):
    with make_env("A") as env:
        _banco, receita = _base_dois_exercicios(env)
        livros = REL.montar_razao(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))["livros"]
        lv = next(x for x in livros if x["conta_id"] == receita.id)
        assert (lv["anterior_dc"], lv["anterior_ind"]) == (D("10000.00"), "C")       # saldo contábil real
        assert (lv["final_dc"], lv["final_ind"]) == (D("10500.00"), "C")
        soma = sum((x["anterior"] if x["natureza"] == "devedora" else -x["anterior"] for x in livros), D("0"))
        assert soma == D("0.00"), "o Razão fecha: Σ dos saldos anteriores com sinal = 0"
        assert "encerramento" in REL.montar_razao(env, dt.date(2002, 1, 1), dt.date(2002, 3, 31))["nota"]


# ---------------------------------------------------------------- 6. exercício pela herança e sem falha calada

def test_exercicio_herda_da_matriz_mais_proxima(make_env, companies):
    from mooduo.orm import Environment

    with make_env("C", allowed="ABC") as env:
        a, b, c = companies["A"], companies["B"], companies["C"]
        env.conn.execute("UPDATE core_company SET parent_id=%s WHERE id=%s", (a, b))   # A › B › C
        env.conn.execute("UPDATE core_company SET parent_id=%s WHERE id=%s", (b, c))
        env.conn.execute("DELETE FROM settings_value WHERE key='financeiro.exercicio_inicio' AND company_id = ANY(%s)",
                         ([a, c],))
        _gravar_exercicio(env, b, "07-01")                                             # só a intermediária tem valor
        filial = Environment(env.conn, user_id=None, company_id=c, company_ids=[c], node_id=env.node_id,
                             node_tag=env.node_tag)                                    # matriz fora das permitidas
        filial.apply_db_context()
        try:
            assert REL.exercicio_info(filial) == ("07-01", None)
            assert REL.inicio_exercicio(filial, dt.date(2026, 8, 1)) == dt.date(2026, 7, 1)
        finally:
            env.apply_db_context()
        assert REL.exercicio_inicio(env.with_company(a)) == "01-01"                    # a raiz não tem valor


def test_exercicio_com_falha_volta_ao_padrao_com_aviso(make_env, monkeypatch, caplog):
    from mooduo.addons.mooduo_settings import models as S

    with make_env("A") as env:
        plano_padrao.aplicar(env)

        def quebra(*_a, **_k):
            raise RuntimeError("EXEMPLO de falha de leitura")

        monkeypatch.setattr(S, "get_value", quebra)
        with caplog.at_level(logging.WARNING, logger="mooduo.financeiro"):
            valor, aviso = REL.exercicio_info(env)
            doc = REL.montar_balancete(env, dt.date(2026, 1, 1), dt.date(2026, 1, 31))
        assert valor == "01-01" and aviso and "padrão 01/01" in aviso
        assert "exercício social" in caplog.text and "EXEMPLO de falha" in caplog.text
        assert aviso in doc["nota"]
        monkeypatch.undo()
        _gravar_exercicio(env, env.company_id, "13-01")
        valor, aviso = REL.exercicio_info(env)
        assert valor == "01-01" and "inválido" in aviso


def test_diagnostico_usa_o_exercicio_da_empresa(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, RECEITA)
        mov = _lancar(env, dt.date(2026, 3, 20), (banco, "70", "0"), (receita, "0", "70"))
        env.conn.execute("UPDATE fin_movimento SET local_created_at=%s WHERE id=%s",
                         (dt.datetime(2026, 5, 2, 10, 0, tzinfo=dt.timezone.utc), mov.id))
        def meu(item):                       # só este lançamento (a suíte pode deixar outros na Empresa A)
            return [x for x in item["itens"] if x["movimento_id"] == str(mov.id)]

        assert meu(G.item6_extemporaneos(env, env.company_id)) == []                   # 01-01: exercício até 31/12/2026
        _gravar_exercicio(env, env.company_id, "04-01")
        achados = meu(G.item6_extemporaneos(env, env.company_id))                      # 04-01: exercício até 31/03/2026
        assert len(achados) == 1 and achados[0]["fim_do_exercicio"] == "2026-03-31"


# ---------------------------------------------------------------- 6.4 do parecer: o JSON diz o que foi examinado

def test_tipos_e_reagrupar_informam_o_que_examinaram(make_env):
    from mooduo.addons.mooduo_financeiro.comandos import CORRECOES_TIPO, _reagrupar, _tipos

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        cid = env.company_id
        env["fin.conta"].create({"codigo": "1.1.02.004.002", "nome": "CÓPIA EXEMPLO", "tipo": "asset_cash"})
        tipos = _tipos(env, cid, Namespace(aplicar=False, por=None))
        ex = tipos["examinadas"]
        assert ex["copias_dos_codigos_alvo"] == 1 and ex["contas_proprias"] >= 1
        assert ex["codigos_alvo"] == len(CORRECOES_TIPO) == 16
        assert ex["compartilhadas_lidas"] == 16 and ex["compartilhadas_fora_do_tipo_novo"] == 0
        assert len(tipos["mudadas"]) == 1
        reag = _reagrupar(env, cid, Namespace(aplicar=False, por=None))
        assert reag["examinadas"]["contas_proprias"] >= 1 and reag["examinadas"]["grupos_compartilhados"] > 0
        assert reag["compartilhados_com_mudanca"] == {"grupos": [], "contas": []}
