"""QA — relatórios contábeis do Financeiro (períodos, formatação, telas, PDF e filtros).

A regra de cálculo (DRE, balanço, balancete, caixa e razão) já tem tests/test_relatorios_financeiros.py e
tests/test_dre.py; aqui entram os atalhos de período, os formatadores, as bordas e as rotas HTTP.
Casos em docs/qa/financeiro.md.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import relatorios as R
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


# ------------------------------------------------------------------ folha no formato do Odoo (só visual)
def _lancar_qa(cid, codigo_caixa="1.1.01.001.557"):
    """Caixa a débito, receita e capital a crédito, para as telas terem dado."""
    with env_commit(cid) as env:
        caixa = env["fin.conta"].create({"codigo": codigo_caixa, "nome": "CAIXA FOLHA QA", "tipo": "asset_cash"})
        rec = F.conta(env, "receita")
        for dia, valor in ((10, "250.50"), (11, "100")):
            F.lancar(env, env["fin.movimento"].create({"tipo": "lancamento", "ref": f"Folha QA {dia}", "data": dt.date(2026, 2, dia), "linha_ids": [
                ("create", {"conta_id": caixa.id, "nome": f"Entrada {dia}", "debito": D(valor)}),
                ("create", {"conta_id": rec.id, "nome": f"Receita {dia}", "credito": D(valor)})]}))
        return caixa.id


@pytest.mark.parametrize("chave", CHAVES)
def test_tela_do_relatorio_deve_ter_control_panel_em_uma_linha_sem_icone_e_sem_aplicar(web_qa, chave):
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get(f"/financeiro/relatorios/{chave}?de=2026-01-01&ate=2026-12-31").text
    assert 'class="o-control-panel fin-cp"' in t and ">PDF</a>" in t and "Imprimir" not in t
    assert "data-fin-busca" in t and "fin-nota-faixa" in t and 'class="fin-folha"' in t
    assert "XLSX" not in t
    # O Aplicar fora do noscript é só o da folha de filtros do celular (escondida no desktop pelo CSS).
    assert t.split("<noscript>")[0].count("Aplicar</button>") == 1 and 'class="fin-filtros-acoes"' in t
    painel = t.split('class="fin-folha"')[0].split("o-control-panel fin-cp")[1]
    assert "fin-filtros" in t and "Mais filtros" not in t
    assert painel.count("<svg") == 1 and 'class="fin-filtro-ico"' in painel    # o funil do botão de filtro é o único ícone
    assert "fin-rel-mais" not in t and "data-fin-sem-auto" not in t
    corpo = t.split('class="fin-folha"')[1]
    assert "R$" not in corpo, "a moeda fica só na nota, não nas células"
    assert "data-fin-folha" in corpo and "o-list" not in corpo


def test_razao_e_caixa_devem_trazer_uma_linha_por_conta_com_saldo_anterior_e_saldo_final(web_qa):
    conta_id = _lancar_qa(web_qa.empresa.id)
    for url in (f"/financeiro/relatorios/razao?conta={conta_id}&de=2026-01-01&ate=2026-12-31",
                "/financeiro/relatorios/caixa?de=2026-01-01&ate=2026-12-31"):
        t = web_qa.get(url).text
        assert "CAIXA FOLHA QA" in t and "Saldo anterior" in t and "Saldo final da conta" in t
        assert 'class="fin-tab fin-tab-livro"' in t and "o-list" not in t.split('class="fin-folha"')[1]
        assert "250,50" in t and "350,50" in t                       # lançamento e saldo acumulado, sem R$


def test_razao_sem_conta_deve_trazer_as_contas_fechadas_e_com_conta_aberta(web_qa):
    conta_id = _lancar_qa(web_qa.empresa.id)
    com = web_qa.get(f"/financeiro/relatorios/razao?conta={conta_id}&de=2026-01-01&ate=2026-12-31").text
    sem = web_qa.get("/financeiro/relatorios/razao?de=2026-01-01&ate=2026-12-31").text
    assert 'data-aberto="1"' in com
    assert "Todas as contas" in sem and sem.count("fin-livro-conta") >= 2 and 'data-aberto="1"' not in sem
    assert 'class="fin-anterior"' in sem and "hidden" in sem.split('class="fin-anterior"')[1][:120]


def test_balanco_deve_levar_o_total_para_o_fim_da_secao_sem_mudar_os_numeros(web_qa):
    _lancar_qa(web_qa.empresa.id)
    de, ate = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
    t = web_qa.get(f"/financeiro/relatorios/balanco?ate={ate.isoformat()}").text
    for titulo in ("Total do ativo", "Total do passivo", "Total do patrimônio líquido", "Total do passivo e do patrimônio líquido"):
        assert titulo in t, titulo
    import re

    def pos(padrao):
        achou = re.search(padrao, t)
        assert achou, padrao
        return achou.start()

    ordem = [pos(p) for p in (r'data-id="b:ativo"', "CAIXA FOLHA QA", r"Total do ativo\s*(?:</span>\s*)?</td>", r'data-id="b:passivo"',
                              r"Total do passivo\s*(?:</span>\s*)?</td>", r'data-id="b:pl"', r"Total do patrimônio líquido\s*(?:</span>\s*)?</td>",
                              r"Total do passivo e do patrimônio líquido\s*(?:</span>\s*)?</td>")]
    assert ordem == sorted(ordem), "o total vem depois das linhas da seção"
    with env_commit(web_qa.empresa.id) as env:
        doc = R.montar_balanco(env, de, ate)
    ativo = next(ln for ln in doc["linhas"] if ln["nome"] == "Ativo")["valores"][0]
    assert W.num_cont(ativo) in t.split("Total do ativo")[1].split("</tr>")[0]


def test_visual_do_balanco_deve_so_reordenar_e_manter_cada_valor():
    linhas = [
        {"nivel": 0, "classe": "total", "codigo": "", "nome": "Ativo", "grupo": "", "valores": [D("10")]},
        {"nivel": 1, "classe": "grupo", "codigo": "1.1", "nome": "CIRCULANTE", "grupo": "", "valores": [D("10")], "contas": []},
        {"nivel": 2, "classe": "conta", "codigo": "1.1.01.001.001", "nome": "CAIXA", "grupo": "", "valores": [D("10")], "contas": []},
        {"nivel": 0, "classe": "total", "codigo": "", "nome": "Passivo", "grupo": "", "valores": [D("4")]},
        {"nivel": 1, "classe": "conta", "codigo": "2.1.01.001.001", "nome": "FORNECEDOR", "grupo": "", "valores": [D("4")], "contas": []},
        {"nivel": 0, "classe": "total", "codigo": "", "nome": "Patrimônio líquido", "grupo": "", "valores": [D("5")]},
        {"nivel": 1, "classe": "conta", "codigo": "2.5.01.001.001", "nome": "CAPITAL", "grupo": "", "valores": [D("5")], "contas": []},
        {"nivel": 1, "classe": "total", "codigo": "", "nome": "Resultado nas contas de receita, custo e despesa", "grupo": "", "valores": [D("1")]},
        {"nivel": 0, "classe": "total", "codigo": "", "nome": "Total do patrimônio líquido", "grupo": "", "valores": [D("6")]},
        {"nivel": 0, "classe": "total", "codigo": "", "nome": "Total do passivo e do patrimônio líquido", "grupo": "", "valores": [D("10")]},
    ]
    doc = W._visual({"chave": "balanco", "linhas": linhas})
    saida = doc["linhas"]
    assert [(ln["tipo"], ln["nome"]) for ln in saida] == [
        ("bloco", "Ativo"), ("grupo", "CIRCULANTE"), ("conta", "CAIXA"), ("subtotal", "Total do ativo"),
        ("bloco", "Passivo"), ("conta", "FORNECEDOR"), ("subtotal", "Total do passivo"),
        ("bloco", "Patrimônio líquido"), ("conta", "CAPITAL"), ("conta", "Resultado nas contas de receita, custo e despesa"),
        ("subtotal", "Total do patrimônio líquido"), ("final", "Total do passivo e do patrimônio líquido")]
    por_nome = {ln["nome"]: ln for ln in saida}
    assert por_nome["Total do ativo"]["valores"] == [D("10")] and por_nome["Total do passivo"]["valores"] == [D("4")]
    assert por_nome["Total do patrimônio líquido"]["valores"] == [D("6")]
    assert por_nome["CAIXA"]["pai"] == por_nome["CIRCULANTE"]["id"] and por_nome["CIRCULANTE"]["pai"] == "b:ativo"
    assert por_nome["Resultado nas contas de receita, custo e despesa"]["pai"] == "b:pl"
    assert por_nome["Total do ativo"]["pai"] is None and por_nome["CIRCULANTE"]["tem_filhos"] and not por_nome["CAIXA"]["tem_filhos"]
    assert len({ln["id"] for ln in saida}) == len(saida), "ids únicos"
    assert "Diferença de balanço" not in por_nome


def test_balanco_com_diferenca_deve_mostrar_a_linha_vermelha_so_quando_existir():
    base = [{"nivel": 0, "classe": "total", "codigo": "", "nome": n, "grupo": "", "valores": [D("1")]}
            for n in ("Ativo", "Passivo", "Patrimônio líquido", "Total do patrimônio líquido", "Total do passivo e do patrimônio líquido")]
    com = W._visual({"chave": "balanco", "linhas": base + [{"nivel": 0, "classe": "total", "codigo": "", "nome": "Diferença de balanço",
                                                          "grupo": "", "valores": [D("3")]}]})["linhas"]
    assert com[-1]["tipo"] == "diferenca" and com[-2]["tipo"] == "final"
    assert not [ln for ln in W._visual({"chave": "balanco", "linhas": base})["linhas"] if ln["tipo"] == "diferenca"]


def test_balancete_deve_manter_a_arvore_e_fechar_com_a_faixa_do_total(web_qa):
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get("/financeiro/relatorios/balancete?de=2026-01-01&ate=2026-12-31").text
    assert 'class="fin-final"' in t and "Total do período" in t and "CAIXA FOLHA QA" in t
    assert "data-pai=" in t and "data-abre" in t
    assert t.count("fin-caixa") == 4                              # uma caixa de período por coluna de valor


def test_dre_da_tela_deve_ter_faixa_nos_subtotais_e_resultado_final_mais_escuro(web_qa):
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get("/financeiro/relatorios/dre?de=2026-01-01&ate=2026-12-31").text
    assert 'class="fin-subtotal"' in t and 'data-id="s:resultado"' in t and "Resultado do exercício" in t
    css = open("mooduo/web/static/financeiro-rel.css", encoding="utf-8").read()
    assert "#E9E9EC" in css and "#DCDCE1" in css and "primary-tint" not in css.split(".fin-tab tr.fin-subtotal")[1].split("}")[0]


def test_filtros_antigos_devem_abrir_a_mesma_visao_com_as_mesmas_opcoes_marcadas(web_qa):
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get("/financeiro/relatorios/dre?periodo=mes&comparar=anterior&detalhe=contas&av=sim&rascunho=1").text
    for marcado in ('name="periodo" value="mes" checked', 'name="comparar" value="anterior" checked',
                    'name="detalhe" value="contas" checked', 'name="av" value="sim" checked', 'name="rascunho" value="1" checked'):
        assert marcado in t, marcado
    assert "Período anterior" in t and "Por conta" in t and "Com rascunho" in t


def test_balanco_deve_manter_atalhos_de_data_no_menu_posicao_em(web_qa):
    t = web_qa.get("/financeiro/relatorios/balanco?ate=2026-03-31").text
    assert "Posição em 31/03/2026" in t and "Fim do trimestre anterior" in t and 'name="ate" value="2026-03-31"' in t


@pytest.mark.parametrize("chave,faixas", [
    ("dre", ['class="subtotal"', 'class="bloco"']),
    ("balanco", ['class="subtotal"', 'class="final"', 'class="bloco"']),
    ("balancete", ['class="final"', 'class="grupo"']),
    ("razao", ['class="subtotal"', 'class="anterior"', 'class="lancamento"']),
    ("caixa", ['class="subtotal"', 'class="anterior"', 'class="lancamento"']),
])
def test_pdf_do_relatorio_deve_trazer_empresa_hierarquia_e_valores_sem_moeda(web_qa, monkeypatch, chave, faixas):
    _lancar_qa(web_qa.empresa.id)
    capturado = {}

    class _Falso:
        def __init__(self, string):
            capturado["html"] = string

        def write_pdf(self):
            return b"%PDF-falso"

    import weasyprint
    monkeypatch.setattr(weasyprint, "HTML", _Falso)
    r = web_qa.get(f"/financeiro/relatorios/{chave}.pdf?de=2026-01-01&ate=2026-12-31")
    assert r.status_code == 200 and r.content == b"%PDF-falso"
    html = capturado["html"]
    corpo = html.split("<body>")[1]
    assert "R$" not in corpo and 'class="empresa"' in corpo
    for faixa in faixas:
        assert faixa in corpo, faixa
    assert "#E9E9EC" in html and "#DCDCE1" in html


# ------------------------------------------------------------------ ajustes depois do PR #164
def test_balanco_nao_deve_repetir_a_conta_raiz_dentro_da_secao(web_qa):
    import re
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get("/financeiro/relatorios/balanco?ate=2026-12-31").text
    assert '<span class="fin-cod">1</span>' not in t and '<span class="fin-cod">2</span>' not in t     # sem "1 ATIVO" nem "2 PASSIVO"
    assert '<span class="fin-cod">1.1</span>' in t                                                      # a árvore começa no nível 2
    ids = set(re.findall(r'data-id="([^"]+)"', t))
    pais = set(re.findall(r'data-pai="([^"]+)"', t))
    assert pais <= ids, "todo filho aponta para uma linha que existe (a seção, quando a raiz sai)"
    assert re.search(r'data-pai="b:ativo"', t), "o nível 2 passa a abrir e fechar junto com a seção"
    assert "CAIXA FOLHA QA" in t and "Total do ativo" in t


def test_celular_deve_ter_regras_para_livros_balancete_cabecalho_e_botao_pdf(web_qa):
    css = (pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "financeiro-rel.css").read_text(encoding="utf-8")
    cel = css.split("@media (max-width: 700px)")[1].split("tema escuro")[0]
    assert "height: 34px" in cel and "calc(var(--n, 0) * 12px)" in cel                       # PDF 34 px e recuo de 12 px por nível
    assert ".fin-filtro-btn" in cel and "width: 34px; height: 34px" in cel                    # botão de filtro 34x34
    assert ".fin-tab-livro .fin-cab-cols { display: none; }" in cel and 'grid-template-areas: "data doc saldo" "hist hist mov"' in cel
    assert "td.fin-zero { display: none; }" in cel and 'content: "("' in cel                  # só o lado com valor; crédito entre parênteses
    assert "background: var(--fr-det)" in cel and "content: attr(data-rot)" in cel           # detalhe do balancete ao tocar, com rótulo
    _lancar_qa(web_qa.empresa.id)
    bal = web_qa.get("/financeiro/relatorios/balancete?de=2026-01-01&ate=2026-12-31").text
    assert "fin-tab-balancete" in bal and 'data-rot="Anterior"' in bal and 'data-rot="Saldo"' in bal
    razao = web_qa.get("/financeiro/relatorios/caixa?de=2026-01-01&ate=2026-12-31").text
    assert "fin-deb" in razao and "fin-cred fin-zero" in razao and "fin-hist" in razao and "fin-sld" in razao


def test_balancete_deve_ter_a_linha_de_datas_so_para_o_celular_com_as_datas_do_cabecalho(web_qa):
    _lancar_qa(web_qa.empresa.id)
    t = web_qa.get("/financeiro/relatorios/balancete?de=2026-02-01&ate=2026-11-30").text
    assert "Anterior até 31/01/2026 · Saldo até 30/11/2026" in t          # as mesmas datas das caixas "Até ..." do cabeçalho
    assert "Até 31/01/2026" in t and "Até 30/11/2026" in t
    for chave in ("dre", "balanco", "razao", "caixa"):
        assert "fin-datas-nota" not in web_qa.get(f"/financeiro/relatorios/{chave}?de=2026-02-01&ate=2026-11-30").text
    css = (pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "financeiro-rel.css").read_text(encoding="utf-8")
    assert ".fin-tab-balancete tr.fin-cab-datas, .fin-tab tr.fin-cab-cel { display: none; }" in css.split("@media (max-width: 700px)")[0]
    cel = css.split("@media (max-width: 700px)")[1].split("tema escuro")[0]
    assert ".fin-tab-balancete tr.fin-cab-datas" in cel and "font-variant-numeric: tabular-nums" in cel

def test_celular_deve_ter_botao_de_filtro_com_contador_e_folha_escondidos_no_desktop(web_qa):
    _lancar_qa(web_qa.empresa.id)
    padrao = web_qa.get("/financeiro/relatorios/balancete").text
    assert 'class="fin-filtro-btn"' in padrao and "fin-filtro-n" not in padrao          # tudo no padrão: sem contador
    assert 'id="fin-filtros-folha"' in padrao and 'data-grupo="Período"' in padrao and 'class="fin-limpar"' in padrao
    com = web_qa.get("/financeiro/relatorios/balancete?rascunho=1").text
    assert 'class="fin-filtro-btn on"' in com and '<span class="fin-filtro-n" aria-hidden="true">1</span>' in com
    razao = web_qa.get("/financeiro/relatorios/razao").text
    assert razao.index('id="fin-filtros-folha"') < razao.index('class="fin-conta')       # conta do razão fora da folha
    css = (pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "financeiro-rel.css").read_text(encoding="utf-8")
    desktop = css.split("@media (max-width: 700px)")[0]
    assert ".fin-filtro-btn, .fin-filtros-titulo, .fin-filtros-acoes { display: none; }" in desktop
    assert ".fin-opts { display: contents; }" in desktop
