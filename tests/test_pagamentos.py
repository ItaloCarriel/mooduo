"""Formas e condições de pagamento: padrões, soma de 100%, geração de parcelas e telas."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_settings import pagamento as P
from mooduo.orm import Filter


def test_padroes_e_resumo(make_env):
    with make_env("A") as env:
        P.garantir_padroes(env)
        P.garantir_padroes(env)                                  # repetir não duplica
        nomes = [c.nome for c in env["pgto.condicao"].search(Filter.TRUE)]
        assert nomes.count("30/60/90 dias") == 1 and "À vista" in nomes
        c = env["pgto.condicao"].search(Filter.eq("nome", "30/60/90 dias"), limit=1)
        assert c.resumo == "30/60/90 dias"
        assert env["pgto.condicao"].search(Filter.eq("nome", "Entrada + 30 dias"), limit=1).resumo == "Entrada + 30 dias"
        assert env["pgto.forma"].search_count(Filter.eq("nome", "PIX")) == 1


def test_formas_padrao_por_empresa_preservam_arquivadas(make_env):
    for empresa in ("A", "B"):
        with make_env(empresa) as env:
            P.garantir_formas_padrao(env)
            pix = env["pgto.forma"].search(Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("nome", "PIX")), limit=1)
            assert pix and pix.company_id == env.company_id
            pix.write({"ativo": False})
            P.garantir_formas_padrao(env)
            assert not pix.browse([pix.id]).ativo
            assert env["pgto.forma"].search_count(Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("nome", "PIX"))) == 1


def test_parcelas_somam_o_total_e_a_ultima_absorve_o_arredondamento(make_env):
    with make_env("A") as env:
        P.garantir_padroes(env)
        c = env["pgto.condicao"].search(Filter.eq("nome", "30/60/90 dias"), limit=1)
        ps = P.gerar_parcelas(env, c.id, D("100.00"), dt.date(2026, 1, 31))
        assert [p["numero"] for p in ps] == [1, 2, 3]
        assert sum(p["valor"] for p in ps) == D("100.00")
        assert ps[0]["vencimento"] == dt.date(2026, 3, 2) and ps[2]["vencimento"] == dt.date(2026, 5, 1)
        avista = env["pgto.condicao"].search(Filter.eq("nome", "À vista"), limit=1)
        assert P.gerar_parcelas(env, avista.id, D("59.90"), dt.date(2026, 5, 5)) == [
            {"numero": 1, "vencimento": dt.date(2026, 5, 5), "valor": D("59.90")}]


def test_condicao_precisa_somar_cem_por_cento(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="100%"):
            env["pgto.condicao"].create({"nome": "Errada", "linha_ids": [{"ordem": 1, "dias": 30, "percentual": D("60")}]})
        with pytest.raises(ValueError, match="ao menos uma parcela"):
            env["pgto.condicao"].create({"nome": "Vazia"})
        ok = env["pgto.condicao"].create({"nome": "Meio a meio", "linha_ids": [
            {"ordem": 1, "dias": 0, "percentual": D("50")}, {"ordem": 2, "dias": 15, "percentual": D("50")}]})
        assert ok.resumo == "Entrada + 15 dias"


def test_telas_de_pagamentos_do_administrador():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as web:
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        for base in ("/configuracoes/formas-pagamento", "/configuracoes/condicoes-pagamento"):
            assert web.get(base).status_code == 200, base
            assert web.get(base + "/novo").status_code == 200, base
        novo = web.get("/configuracoes/formas-pagamento/novo")
        assert "Empresa" in novo.text and "Empresa A" in novo.text
        assert "À vista" in web.get("/configuracoes/condicoes-pagamento").text
        assert "Formas de pagamento" in web.get("/configuracoes").text   # Configurações › Operação
