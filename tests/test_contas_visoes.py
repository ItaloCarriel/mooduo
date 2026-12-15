"""Lista, kanban agrupado e painel das telas Contas a pagar e Contas a receber (``/contas/pagar``/``/contas/receber``).

O kanban agrupa os títulos em aberto por situação (vencidos, vence hoje, parciais, a vencer) e o painel soma os
mesmos títulos (``servico.painel_contas``): total em aberto, vencido, próximos 7/30 dias, baixado no mês, faixas de
vencimento e maiores parceiros. A alternância lista/kanban/painel fica no topo das três visões e a última escolha é
lembrada na sessão, por tela."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from tests.test_contas_tiles import FILTRO, TELAS, _contrapartida, _pagar, _receber


def _ativo(rotulo, html):
    """Botão da visão marcado: com o painel no seletor (três modos, PRs #302/#323) o ativo usa aria-current="page";
    sem o painel, aria-pressed="true" (produção)."""
    return any(f'aria-label="Ver como {rotulo}" {a}' in html for a in ('aria-pressed="true"', 'aria-current="page"'))


RE_COLUNA = re.compile(r'data-situacao="([a-z_]+)"')


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_painel_soma_os_titulos_do_lado(make_env):
    from mooduo.addons.mooduo_fatura import servico as F

    with make_env("A") as env:
        hoje = F._hoje(env)
        antes = F.painel_contas(env, "receber", hoje)

        vencido = _receber(env, "VIS-VENC", "100")
        vencido.write({"vencimento": hoje - dt.timedelta(days=3)})
        do_dia = _receber(env, "VIS-HOJE", "50")
        do_dia.write({"vencimento": hoje})
        semana = _receber(env, "VIS-SEMANA", "70")
        semana.write({"vencimento": hoje + dt.timedelta(days=5)})
        parcial = _receber(env, "VIS-PARCIAL", "200")
        parcial.write({"vencimento": hoje + dt.timedelta(days=40)})
        F.pagar_ou_receber(env, _contrapartida(env, parcial).id, F.diarios_de_pagamento(env)[0].id, valor=D("40"))

        depois = F.painel_contas(env, "receber", hoje)
        assert depois["total"] - antes["total"] == D("380")            # 100 + 50 + 70 + (200 - 40)
        assert depois["quantidade"] - antes["quantidade"] == 4
        assert depois["vencido"] - antes["vencido"] == D("100")
        assert depois["vence_hoje"] - antes["vence_hoje"] == D("50")
        assert depois["proximos_7"] - antes["proximos_7"] == D("120")  # hoje + próximos 5 dias
        assert depois["proximos_30"] - antes["proximos_30"] == D("120")
        assert depois["parcial"] - antes["parcial"] == D("160")
        assert depois["baixado_mes"] - antes["baixado_mes"] == D("40")
        faixas = {f["rotulo"]: f["total"] for f in depois["faixas"]}
        antes_faixas = {f["rotulo"]: f["total"] for f in antes["faixas"]}
        assert faixas["Vencido"] - antes_faixas["Vencido"] == D("100")
        assert faixas["Depois de 30 dias"] - antes_faixas["Depois de 30 dias"] == D("160")
        assert sum(f["total"] for f in depois["faixas"]) == depois["total"]
        # o lado a pagar não mistura os títulos a receber
        pagar = _pagar(env, "VIS-PAGAR", qtd="1", preco="30")
        titulos_pagar = F.titulos_contas(env, "pagar")
        assert any(str(t["parcela_id"]) == str(pagar.id) for t in titulos_pagar)
        assert all(str(t["parcela_id"]) != str(vencido.id) for t in titulos_pagar)
        # situação de cada título novo (coluna do kanban)
        por_id = {str(t["parcela_id"]): F.situacao_titulo(t, hoje) for t in F.titulos_contas(env, "receber")}
        assert por_id[str(vencido.id)] == "vencido"
        assert por_id[str(do_dia.id)] == "vence_hoje"
        assert por_id[str(semana.id)] == "a_vencer"
        assert por_id[str(parcial.id)] == "parcial"


def test_tres_visoes_com_alternancia_no_topo(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    for papel, url in TELAS.items():
        base = f"{url}?f={FILTRO[papel]}&pd=1"
        for visao, rotulo in (("list", "lista"), ("kanban", "kanban"), ("painel", "painel")):
            html = web.get(f"{base}&view={visao}").text
            for outra in ("lista", "kanban", "painel"):
                assert f'aria-label="Ver como {outra}"' in html, (papel, visao, outra)
            assert _ativo(rotulo, html), (papel, visao)
            assert 'data-lista-celular="1"' in html, (papel, visao)   # alternância visível também no celular
        kanban = web.get(f"{base}&view=kanban").text
        assert RE_COLUNA.findall(kanban) == ["vencido", "vence_hoje", "parcial", "a_vencer"], papel
        painel = web.get(f"{base}&view=painel").text
        for texto in ("Total em aberto", "Vencido", "Próximos 7 dias", "Próximos 30 dias",
                      "Vencimento dos títulos em aberto"):
            assert texto in painel, (papel, texto)


def test_ultima_visao_e_lembrada_por_tela(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    web.get("/contas/receber?f=contas_receber&pd=1&view=painel")
    html = web.get("/contas/receber?f=contas_receber&pd=1").text     # sem view: volta ao painel
    assert _ativo("painel", html)
    web.get("/contas/receber?f=contas_receber&pd=1&view=list")
    html = web.get("/contas/receber?f=contas_receber&pd=1").text
    assert _ativo("lista", html)
