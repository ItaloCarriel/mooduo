"""Sequências de numeração: padrão dos módulos, formato configurável, recomeço por ano/mês e telas."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt

import pytest

from mooduo.addons.mooduo_settings import sequencia as S


def test_formato_com_variaveis_e_digitos():
    d = dt.date(2026, 3, 9)
    assert S.formatar("PED/{ano}/", "", 5, 1, d) == "PED/2026/00001"
    assert S.formatar("V{ano2}{mes}-", "/{dia}", 3, 42, d) == "V2603-042/09"
    assert S.periodo("ano", d) == "2026" and S.periodo("mes", d) == "202603" and S.periodo("nunca", d) == ""


def test_proximo_avanca_recomeca_e_respeita_o_incremento(make_env):
    with make_env("A") as env:
        a = S.proximo(env, "teste.doc", dt.date(2026, 5, 1))
        b = S.proximo(env, "teste.doc", dt.date(2026, 6, 1))
        assert (a, b) == ("00001", "00002")
        seq = env["settings.sequencia"].search(__import__("mooduo.orm", fromlist=["Filter"]).Filter.eq("codigo", "teste.doc"), limit=1)
        seq.write({"prefixo": "T/{ano}/", "digitos": 4, "incremento": 5, "proximo": 10})
        assert S.proximo(env, "teste.doc", dt.date(2026, 7, 1)) == "T/2026/0010"
        assert S.proximo(env, "teste.doc", dt.date(2026, 7, 2)) == "T/2026/0015"
        assert S.proximo(env, "teste.doc", dt.date(2027, 1, 2)) == "T/2027/0001"          # virou o ano
        seq.write({"reiniciar": "nunca"})
        assert S.proximo(env, "teste.doc", dt.date(2028, 1, 2)) == "T/2028/0006"          # não recomeça
        with pytest.raises(ValueError, match="mínimo"):
            seq.write({"digitos": 0})


def test_tela_de_sequencias_do_administrador():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as web:
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = web.get("/configuracoes/sequencias")
        assert r.status_code == 200 and "Sequências" in r.text
        assert "Sequências" in web.get("/configuracoes").text
        assert web.get("/configuracoes/sequencias/novo").status_code == 200


def test_sequencia_criada_depois_dos_documentos_nao_repete_numero(make_env):
    from mooduo.addons.mooduo_settings import sequencia as S

    S.registrar_padrao("teste.col", "Teste", "COL-", digitos=3, reiniciar="nunca", modelo="core.produto", campo="sku")
    with make_env("A") as env:
        for n in (1, 2, 5):
            env["core.produto"].create({"sku": f"COL-{n:03d}", "nome": f"x{n}"})
        assert S.proximo(env, "teste.col") == "COL-006"          # pula o que já existe
        assert S.proximo(env, "teste.col") == "COL-007"
