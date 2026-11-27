"""QA — relatórios contábeis do Financeiro (períodos, formatação, telas, PDF e filtros).

A regra de cálculo (DRE, balanço, balancete, caixa e razão) já tem tests/test_relatorios_financeiros.py e
tests/test_dre.py; aqui entram os atalhos de período, os formatadores, as bordas e as rotas HTTP.
Casos em docs/qa/financeiro.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import relatorios as R
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


class _Web:
    """Importa mooduo.web.financeiro_web só quando usado: o app exige os modelos já registrados (como no CLI)."""

    def __getattr__(self, nome):
        from pathlib import Path

        import mooduo.addons
        from mooduo.modules.installer import import_models

        import_models(sorted(p.name for p in Path(mooduo.addons.__file__).parent.iterdir()
                             if p.is_dir() and p.name.startswith("mooduo_")))
        import mooduo.web.app  # noqa: F401  (carrega o app primeiro: evita import circular)
        from mooduo.web import financeiro_web

        return getattr(financeiro_web, nome)


W = _Web()


# ------------------------------------------------------------------ períodos
@pytest.mark.parametrize("chave,hoje,esperado", [
    ("ano_hoje", dt.date(2026, 5, 20), (dt.date(2026, 1, 1), dt.date(2026, 5, 20))),
    ("mes", dt.date(2026, 2, 10), (dt.date(2026, 2, 1), dt.date(2026, 2, 28))),
    ("mes", dt.date(2028, 2, 10), (dt.date(2028, 2, 1), dt.date(2028, 2, 29))),             # bissexto
    ("mes_anterior", dt.date(2026, 3, 31), (dt.date(2026, 2, 1), dt.date(2026, 2, 28))),
    ("mes_anterior", dt.date(2026, 1, 15), (dt.date(2025, 12, 1), dt.date(2025, 12, 31))),   # vira o ano
    ("trimestre", dt.date(2026, 5, 20), (dt.date(2026, 4, 1), dt.date(2026, 6, 30))),
    ("trimestre", dt.date(2026, 12, 31), (dt.date(2026, 10, 1), dt.date(2026, 12, 31))),
    ("trimestre_anterior", dt.date(2026, 5, 20), (dt.date(2026, 1, 1), dt.date(2026, 3, 31))),
    ("trimestre_anterior", dt.date(2026, 2, 1), (dt.date(2025, 10, 1), dt.date(2025, 12, 31))),   # vira o ano
    ("ano", dt.date(2026, 5, 20), (dt.date(2026, 1, 1), dt.date(2026, 12, 31))),
    ("ano_anterior", dt.date(2026, 5, 20), (dt.date(2025, 1, 1), dt.date(2025, 12, 31))),
])
def test_atalhos_de_periodo_devem_devolver_o_intervalo_correto(chave, hoje, esperado):
    assert R.periodo_por_atalho(chave, hoje) == esperado


def test_atalho_desconhecido_ou_personalizado_deve_devolver_none():
    assert R.periodo_por_atalho("personalizado") is None and R.periodo_por_atalho("xyz") is None


def test_periodo_deve_completar_datas_e_inverter_quando_de_maior_que_ate():
    hoje = dt.date(2026, 5, 20)
    assert R.periodo(None, None, hoje) == (dt.date(2026, 1, 1), hoje)
    assert R.periodo(dt.date(2026, 3, 1), None, hoje) == (dt.date(2026, 3, 1), hoje)
    assert R.periodo(None, dt.date(2025, 6, 30), hoje) == (dt.date(2025, 1, 1), dt.date(2025, 6, 30))
    assert R.periodo(dt.date(2026, 9, 1), dt.date(2026, 2, 1), hoje) == (dt.date(2026, 2, 1), dt.date(2026, 9, 1))


def test_nome_do_pdf_deve_trazer_titulo_e_periodo():
    doc = {"titulo": "DRE", "de": dt.date(2026, 1, 1), "ate": dt.date(2026, 3, 31)}
    assert R.nome_pdf(doc) == "DRE 01-01-2026 a 31-03-2026.pdf"


# ------------------------------------------------------------------ formatadores
@pytest.mark.parametrize("valor,texto", [
    (None, ""), ("", ""), (D("0"), "0,00"), (D("1234.5"), "1.234,50"), (D("-1234.5"), "(1.234,50)"),
    (D("-0.004"), "0,00"), (1000000, "1.000.000,00"), ("abc", "abc"), (D("0.005"), "0,01"),
])
def test_num_cont_deve_formatar_em_reais_com_negativo_entre_parenteses(valor, texto):
    assert W.num_cont(valor) == texto


@pytest.mark.parametrize("valor,texto", [(None, "—"), (D("0"), "0,0%"), (D("12.34"), "12,3%"), (D("-5"), "(5,0%)"),
                                         (D("1234.56"), "1.234,6%")])
def test_pct_cont_deve_formatar_percentual_com_uma_casa(valor, texto):
    assert W.pct_cont(valor) == texto


def test_data_e_uuid_do_filtro_devem_ignorar_valor_invalido():
    assert W._data("2026-02-30") is None and W._data("") is None and W._data(None) is None
    assert W._data(" 2026-05-01T10:00 ") == dt.date(2026, 5, 1)
    assert W._uuid("não é uuid") is None and W._uuid("") is None
    u = uuid.uuid4()
    assert W._uuid(f" {u} ") == u


# ------------------------------------------------------------------ montagem sem movimento
def test_relatorios_de_empresa_sem_movimento_devem_vir_vazios_e_equilibrados(make_env):
    with make_env("A") as env:
        de, ate = dt.date(2020, 1, 1), dt.date(2020, 1, 31)                # período sem nenhum lançamento
        for chave in ("dre", "balanco", "caixa", "balancete", "razao"):
            doc = W._MONTAR[chave](env, de, ate)
            assert doc["chave"] == chave and doc["de"] == de and doc["ate"] == ate
        balanco = R.montar_balanco(env, de, ate)
        ativo = next(ln for ln in balanco["linhas"] if ln["nome"] == "Ativo" and ln["classe"] == "total")["valores"][0]
        assert ativo == D("0.00")


def test_dre_deve_ignorar_lancamento_fora_do_periodo_e_incluir_rascunho_so_se_pedido(make_env):
    with make_env("A") as env:
        caixa = env["fin.conta"].create({"codigo": "1.1.01.001.777", "nome": "CAIXA QA", "tipo": "asset_cash"})
        receita = F.conta(env, "receita")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "data": dt.date(2019, 3, 10), "linha_ids": [
            ("create", {"conta_id": caixa.id, "debito": D("40")}), ("create", {"conta_id": receita.id, "credito": D("40")})]})
        F.lancar(env, mov)
        rasc = env["fin.movimento"].create({"tipo": "lancamento", "data": dt.date(2019, 3, 12), "linha_ids": [
            ("create", {"conta_id": caixa.id, "debito": D("7")}), ("create", {"conta_id": receita.id, "credito": D("7")})]})
        fora = R.montar_dre(env, dt.date(2020, 1, 1), dt.date(2020, 12, 31))
        dentro = R.montar_dre(env, dt.date(2019, 1, 1), dt.date(2019, 12, 31))
        com_rascunho = R.montar_dre(env, dt.date(2019, 1, 1), dt.date(2019, 12, 31), rascunho=True)

        def bruta(doc):
            return next(ln for ln in doc["linhas"] if ln["nome"] == "Receita operacional bruta")["valores"][0]

        assert bruta(fora) == D("0.00") and bruta(dentro) == D("40.00") and bruta(com_rascunho) == D("47.00")
        assert rasc.estado == "rascunho"


def test_razao_de_conta_inexistente_ou_sem_filtro_nao_deve_quebrar(make_env):
    with make_env("A") as env:
        de, ate = dt.date(2020, 1, 1), dt.date(2020, 12, 31)
        assert R.montar_razao(env, de, ate, uuid.uuid4())["livros"] == []
        assert isinstance(R.montar_razao(env, de, ate)["livros"], list)


# ------------------------------------------------------------------ telas e PDF
CHAVES = ["dre", "balanco", "caixa", "balancete", "razao"]


@pytest.mark.parametrize("chave", CHAVES)
def test_tela_do_relatorio_deve_abrir_com_padroes_e_link_de_pdf(web_qa, chave):
    r = web_qa.get(f"/financeiro/relatorios/{chave}")
    assert r.status_code == 200 and f"/financeiro/relatorios/{chave}.pdf" in r.text


@pytest.mark.parametrize("chave", CHAVES)
def test_pdf_do_relatorio_deve_vir_como_anexo_pdf(web_qa, chave):
    r = web_qa.get(f"/financeiro/relatorios/{chave}.pdf?de=2026-01-01&ate=2026-03-31")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"
    cd = r.headers["content-disposition"]
    assert "attachment" in cd and "01-01-2026 a 31-03-2026" in cd and "filename*=UTF-8''" in cd and cd.isascii()


def test_pdf_de_relatorio_desconhecido_deve_redirecionar_para_a_dre(web_qa):
    r = web_qa.get("/financeiro/relatorios/inexistente.pdf", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/financeiro/relatorios/dre"


@pytest.mark.parametrize("consulta", [
    "periodo=mes", "periodo=trimestre_anterior", "periodo=ano_anterior", "periodo=personalizado&de=2026-01-01&ate=2026-02-01",
    "de=2026-06-01&ate=2026-01-01",                           # invertido: a tela corrige
    "de=lixo&ate=2026-02-30",                                 # datas inválidas: cai no padrão
    "comparar=anterior", "comparar=ano", "comparar=mensal", "comparar=qualquer",
    "detalhe=resumo", "detalhe=contas", "detalhe=xyz", "rascunho=1", "av=nao", "av=sim",
    f"diario={uuid.uuid4()}", "diario=nao-e-uuid",
])
def test_dre_deve_aceitar_todas_as_combinacoes_de_filtro_sem_erro(web_qa, consulta):
    r = web_qa.get(f"/financeiro/relatorios/dre?{consulta}")
    assert r.status_code == 200


def test_balanco_deve_oferecer_atalhos_de_data_e_aceitar_posicao_personalizada(web_qa):
    r = web_qa.get("/financeiro/relatorios/balanco?ate=2026-03-31&rascunho=1")
    assert r.status_code == 200 and "Fim do mês anterior" in r.text and "Fim do ano anterior" in r.text
    assert web_qa.get("/financeiro/relatorios/balanco?ate=lixo").status_code == 200


def test_razao_deve_filtrar_pela_conta_e_mostrar_os_lancamentos(web_qa):
    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        caixa = env["fin.conta"].create({"codigo": "1.1.01.001.555", "nome": "CAIXA RAZAO QA", "tipo": "asset_cash"})
        rec = F.conta(env, "receita")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Razão QA", "data": dt.date(2026, 2, 10),
                                           "linha_ids": [("create", {"conta_id": caixa.id, "nome": "Entrada QA", "debito": D("12.34")}),
                                                         ("create", {"conta_id": rec.id, "nome": "Receita QA", "credito": D("12.34")})]})
        F.lancar(env, mov)
        conta_id = caixa.id
    r = web_qa.get(f"/financeiro/relatorios/razao?conta={conta_id}&de=2026-01-01&ate=2026-12-31")
    assert r.status_code == 200 and "12,34" in r.text and "CAIXA RAZAO QA" in r.text
    sem = web_qa.get(f"/financeiro/relatorios/razao?conta={uuid.uuid4()}&de=2026-01-01&ate=2026-12-31")
    assert sem.status_code == 200 and "12,34" not in sem.text


def test_dre_da_tela_deve_somar_a_receita_lancada_na_empresa(web_qa):
    cid = web_qa.empresa.id
    with env_commit(cid) as env:
        caixa = env["fin.conta"].create({"codigo": "1.1.01.001.556", "nome": "CAIXA DRE QA", "tipo": "asset_cash"})
        rec = F.conta(env, "receita")
        F.lancar(env, env["fin.movimento"].create({"tipo": "lancamento", "data": dt.date(2026, 2, 10), "linha_ids": [
            ("create", {"conta_id": caixa.id, "debito": D("4321.09")}), ("create", {"conta_id": rec.id, "credito": D("4321.09")})]}))
    r = web_qa.get("/financeiro/relatorios/dre?de=2026-01-01&ate=2026-12-31")
    assert "4.321,09" in r.text
    outro = web_qa.get("/financeiro/relatorios/dre?de=2025-01-01&ate=2025-12-31")
    assert "4.321,09" not in outro.text


def test_relatorios_exigem_login():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        for chave in CHAVES:
            r = anonimo.get(f"/financeiro/relatorios/{chave}", follow_redirects=False)
            assert r.status_code == 303 and "/login" in r.headers["location"], chave
            r = anonimo.get(f"/financeiro/relatorios/{chave}.pdf", follow_redirects=False)
            assert r.status_code == 303 and "/login" in r.headers["location"], chave
