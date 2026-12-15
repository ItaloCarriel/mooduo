"""Painel inicial do salão e da barbearia: números lidos da agenda, das OS fechadas, dos itens e das faturas."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_core import segmentos as S
from mooduo.addons.mooduo_salao import models as _models_salao  # noqa: F401  (registra o ramo)
from mooduo.addons.mooduo_salao import servicos as SA
from mooduo.addons.mooduo_service import painel as PN
from mooduo.addons.mooduo_service import servico as SV
from mooduo.orm import Filter


def _filtros_da_busca(modelo: str) -> set:
    """Nomes dos filtros e agrupamentos da visão de busca do modelo (o que o ``?f=`` e o ``?g=`` aceitam)."""
    import pathlib
    import xml.etree.ElementTree as ET

    raiz = ET.parse(pathlib.Path(PN.__file__).parent / "views" / "servico_views.xml").getroot()
    return {f.get("name") for v in raiz.iter("view") if v.get("model") == modelo and v.get("type") == "search"
            for f in v.iter("filter")}


def _links(html_texto: str) -> list:
    import html
    import re

    return [html.unescape(h) for h in re.findall(r'href="([^"]+)"', html_texto)]


def _hoje_as(h: int, m: int = 0) -> dt.datetime:
    base = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return base + dt.timedelta(hours=h, minutes=m)


def _salao_com_dados(env):
    """Empresa de salão com uma profissional, quatro agendamentos de hoje (um por estado) e uma OS recebida de R$ 80."""
    env.conn.execute("UPDATE core_company SET atividade = 'servicos.salao' WHERE id = %s", (env.company_id,))
    SA.garantir_servicos(env)
    corte = env["svc.tipo"].search(Filter.eq("codigo", "salao_corte_feminino"), limit=1)
    prof = env["core.parceiro"].create({"nome": "Ana Cabeleireira", "tipo_pessoa": "fisica", "eh_funcionario": True})
    outra = env["core.parceiro"].create({"nome": "Bia Manicure", "tipo_pessoa": "fisica", "eh_funcionario": True})
    cli = env["core.parceiro"].create({"nome": "Cliente Painel", "tipo_pessoa": "fisica", "eh_cliente": True})
    for h, estado, quem in ((9, "concluido", prof), (10, "faltou", prof), (11, "chegou", prof), (14, "agendado", outra)):
        env["svc.agendamento"].create({"tipo_id": corte.id, "tecnico_id": quem.id, "cliente_id": cli.id, "estado": estado,
                                       "inicio": _hoje_as(h), "fim": _hoje_as(h, 30)})
    # amanhã: garante um "próximo cliente" qualquer que seja a hora em que o teste roda
    env["svc.agendamento"].create({"tipo_id": corte.id, "tecnico_id": outra.id, "cliente_id": cli.id, "estado": "agendado",
                                   "inicio": _hoje_as(24 + 10), "fim": _hoje_as(24 + 10, 30)})
    mao = env["core.produto"].create({"sku": "PNL-MO", "nome": "Corte", "preco_base": D("80"), "mao_de_obra": True})
    os_ = env["svc.ordem"].create({
        "parceiro_id": cli.id, "defeito": "Corte", "tipo_id": corte.id, "atende": "nenhum", "funcionario_id": prof.id,
        "item_ids": [("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("80"),
                                 "comissao_percentual": D("10")})]})
    mov = SV.receber(env, os_)
    return {"prof": prof, "outra": outra, "cli": cli, "mov": mov}


def test_limites_do_periodo():
    agora = dt.datetime(2030, 12, 15, 14, 30).astimezone()
    mes = PN.limites("mes", agora)
    assert (mes["inicio"].year, mes["inicio"].month, mes["inicio"].day) == (2030, 12, 1)
    assert (mes["fim"].year, mes["fim"].month, mes["fim"].day) == (2031, 1, 1)
    hoje = PN.limites("hoje", agora)
    assert hoje["inicio"] == hoje["hoje"] and hoje["fim"] - hoje["inicio"] == dt.timedelta(days=1)


def test_gerente_ve_agenda_faturamento_servicos_e_comissao(make_env):
    with make_env("A") as env:
        dados = _salao_com_dados(env)
        d = PN.painel(env, periodo="hoje", papel="gerente")
        assert d["agenda"]["total"] == 4
        assert d["agenda"]["por_estado"]["concluido"] == 1 and d["agenda"]["por_estado"]["faltou"] == 1
        assert d["agenda"]["por_estado"]["chegou"] == 1 and d["agenda"]["por_estado"]["agendado"] == 1
        assert d["agenda"]["taxa_falta"] == 50                      # 1 falta em 2 atendimentos realizados
        profs = {p["profissional"]: p["itens"] for p in d["agenda_hoje"]}
        assert [i["hora"] for i in profs["Ana Cabeleireira"]] == sorted(i["hora"] for i in profs["Ana Cabeleireira"])
        assert len(profs["Ana Cabeleireira"]) == 3 and len(profs["Bia Manicure"]) == 1
        fin = d["financeiro"]
        assert fin["faturamento"] == dados["mov"].valor_total == D("80.00")
        assert fin["os"] == 1 and fin["ticket"] == D("80.00") and fin["clientes"] == 1 and fin["novos"] == 1
        assert len(fin["serie"]) == PN.SERIE_DIAS and fin["serie"][-1]["valor"] == D("80.00") and fin["serie"][-1]["pct"] == 100
        assert d["servicos"][0]["nome"] == "Corte feminino" and d["servicos"][0]["qtd"] == 1
        assert d["servicos"][0]["valor"] == D("80.00")
        assert d["comissao"][0]["nome"] == "Ana Cabeleireira" and d["comissao"][0]["valor"] == D("8.00")
        assert d["proximos"] and all(p["estado"] in ("agendado", "chegou") for p in d["proximos"])
        assert any(p["profissional"] == "Bia Manicure" for p in d["proximos"])        # o de amanhã (ou o das 14h, se ainda não passou)
        # o mês inclui o dia de hoje
        mes = PN.painel(env, periodo="mes", papel="gerente")
        assert mes["financeiro"]["faturamento"] >= D("80.00") and mes["agenda"]["total"] >= 4


def test_recepcao_ve_a_agenda_mas_nao_o_dinheiro(make_env):
    with make_env("A") as env:
        _salao_com_dados(env)
        d = PN.painel(env, periodo="hoje", papel="atendente")
        assert d["agenda"]["total"] == 4 and d["servicos"]
        assert d["financeiro"] is None and d["comissao"] is None
        assert all(s["valor"] is None for s in d["servicos"])


def test_profissional_ve_so_o_que_e_dele(make_env):
    with make_env("A") as env:
        dados = _salao_com_dados(env)
        dela = PN.painel(env, periodo="hoje", papel="tecnico", tecnico_id=dados["prof"].id)
        assert dela["agenda"]["total"] == 3                          # os 3 da Ana; o da Bia fica de fora
        assert [p["profissional"] for p in dela["agenda_hoje"]] == ["Ana Cabeleireira"]
        assert dela["financeiro"] is None
        assert [c["nome"] for c in dela["comissao"]] == ["Ana Cabeleireira"] and dela["comissao"][0]["valor"] == D("8.00")
        da_outra = PN.painel(env, periodo="hoje", papel="tecnico", tecnico_id=dados["outra"].id)
        assert da_outra["agenda"]["total"] == 1 and da_outra["servicos"] == [] and da_outra["comissao"] == []
        sem_cadastro = PN.painel(env, periodo="hoje", papel="tecnico", tecnico_id=None)
        assert sem_cadastro["agenda"]["total"] == 0 and sem_cadastro["agenda_hoje"] == []


def test_painel_nao_mistura_empresas(make_env):
    with make_env("A") as env:
        _salao_com_dados(env)
    with make_env("B") as env:
        d = PN.painel(env, periodo="mes", papel="gerente")
        assert d["agenda"]["total"] == 0 and d["financeiro"]["faturamento"] == D("0") and d["servicos"] == []


# ----------------------------------------------------------------------------- páginas
@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


@pytest.mark.parametrize("chave,modulo,titulo", [("salao", "mooduo_salao", "Salão de beleza"),
                                                  ("barbearia", "mooduo_barbearia", "Barbearia")])
def test_pagina_do_painel_abre_e_os_cards_levam_as_listas_filtradas(web, conn, companies, chave, modulo, titulo):
    from mooduo.seed import ADMIN_PASSWORD

    c = companies["C"]
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service", modulo})
        S.limpar_cache()
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        r = web.get(f"/{chave}")
        assert r.status_code == 200 and "Agenda de hoje" in r.text and "Próximos clientes" in r.text
        # o card "Agenda de hoje" abre a lista com o período do dia (dp_svc_de/dp_svc_ate), como em produção
        assert re.search(rf"/servicos/agendamentos\?view=list(&amp;|&)pd=1(&amp;|&)dp_svc=1(&amp;|&)app={chave}", r.text)
        mes = web.get(f"/{chave}?periodo=mes")
        assert mes.status_code == 200 and "Este mês" in mes.text
        # os links dos cards abrem as listas do Serviços com filtros que existem nas visões de busca
        # (não abre as listas aqui: elas criam os tipos padrão no banco, o que mudaria outros testes)
        from urllib.parse import parse_qs, urlparse

        ag, os_ = _filtros_da_busca("svc.agendamento"), _filtros_da_busca("svc.ordem")
        for pagina in (r, mes):
            ligacoes = _links(pagina.text)
            de_agenda = [x for x in ligacoes if x.startswith("/servicos/agendamentos?")]
            de_os = [x for x in ligacoes if x.startswith("/servicos?")]
            assert de_agenda and de_os
            for x in de_agenda:
                q = parse_qs(urlparse(x).query)
                assert q["app"] == [chave] and set(q.get("f", [])) <= ag, x
            for x in de_os:
                q = parse_qs(urlparse(x).query)
                assert q["app"] == [chave] and set(q.get("f", [])) | set(q.get("g", [])) <= os_, x
        # o outro ramo não tem o painel para essa empresa
        outro = "barbearia" if chave == "salao" else "salao"
        assert web.get(f"/{outro}").status_code == 404
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
        S.limpar_cache()
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
