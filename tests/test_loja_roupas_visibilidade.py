"""Loja de roupas só para empresa do segmento vestuário: segmento novo no banco, grade de apps, Apps e acesso direto."""

from __future__ import annotations

import contextlib
import sys
import types

import psycopg
import pytest
from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from mooduo.addons.mooduo_core import models as K
from mooduo.addons.mooduo_escrituracao.leiautes.efd_contribuicoes.v006 import _nat_pj_atividade
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

MODULO = "mooduo_loja_roupas"


# --------------------------------------------------------------------------- segmento no ORM e no banco
def test_segmento_vestuario_aceito_pelo_orm_e_pelo_banco(make_env, companies):
    assert dict(K.SEGMENTOS)["vestuario"] == "Vestuário"
    with make_env("A") as env:
        empresa = env["core.company"].browse(companies["A"])
        empresa.write({"segmento": "vestuario"})
        assert env.conn.execute("SELECT segmento FROM core_company WHERE id = %s",
                                (companies["A"],)).fetchone()[0] == "vestuario"
        with pytest.raises(ValueError, match="Segmento"):
            empresa.write({"segmento": "inventado"})
        # o banco aceita o valor novo direto no SQL e recusa o inventado pelo CHECK
        env.conn.execute("UPDATE core_company SET segmento = 'vestuario' WHERE id = %s", (companies["B"],))
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE core_company SET segmento = 'inventado' WHERE id = %s", (companies["A"],))
        definicao = env.conn.execute(
            """SELECT pg_get_constraintdef(oid) FROM pg_constraint
                WHERE conrelid = 'core_company'::regclass AND conname = 'core_company_segmento_check'""").fetchone()[0]
        assert all(s in definicao for s in ("varejo", "restaurante", "servicos", "vestuario"))


def test_insert_de_empresa_com_vestuario_passa_e_inventado_nao(make_env, companies):
    with make_env("A") as env:
        cols = [r[0] for r in env.conn.execute(
            """SELECT column_name FROM information_schema.columns
                WHERE table_name = 'core_company' AND is_generated = 'NEVER' AND column_default IS NULL
                  AND column_name NOT IN ('id', 'cnpj', 'segmento', 'parent_id', 'parceiro_id')""")]
        # parceiro_id fica de fora: o índice único core_company_parceiro recusa repetir o parceiro da empresa A
        lista = ", ".join(cols)
        sql = (f"INSERT INTO core_company (id, cnpj, segmento, {lista}) "
               f"SELECT gen_random_uuid(), %s, %s, {lista} FROM core_company WHERE id = %s")
        env.conn.execute(sql, ("99888777000100", "vestuario", companies["A"]))     # cópia da empresa A, como loja de roupas
        assert env.conn.execute("SELECT segmento FROM core_company WHERE cnpj = '99888777000100'").fetchone()[0] == "vestuario"
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute(sql, ("99888777000101", "inventado", companies["A"]))


def test_efd_contribuicoes_v006_trata_vestuario_como_comercio():
    empresa = types.SimpleNamespace(escrituracao_atividade="1", segmento="vestuario")
    assert _nat_pj_atividade(empresa) == "2"
    assert _nat_pj_atividade(types.SimpleNamespace(escrituracao_atividade="1", segmento="varejo")) == "2"


# --------------------------------------------------------------------------- telas
@contextlib.contextmanager
def _empresa_do_admin_com(conn, segmento: str):
    """Troca (de verdade, o TestClient usa outra conexão) o segmento da empresa ativa do admin e desfaz no fim."""
    cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    antes = conn.execute("SELECT segmento FROM core_company WHERE id = %s", (cid,)).fetchone()[0]
    with conn.transaction():
        conn.execute("UPDATE core_company SET segmento = %s WHERE id = %s", (segmento, cid))
    try:
        yield cid
    finally:
        with conn.transaction():
            conn.execute("UPDATE core_company SET segmento = %s WHERE id = %s", (antes, cid))


def _cliente():
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    c = TestClient(W.app)
    c.__enter__()
    c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    return c


def test_funcoes_de_segmento_usam_o_contexto():
    from mooduo.web import app as W

    ctx = {"company_id": 1, "companies": [{"id": 1, "segmento": "vestuario"}, {"id": 2, "segmento": "varejo"}]}
    assert W.segmento_ativo(ctx) == "vestuario"
    assert W.modulo_do_segmento(MODULO, "vestuario") and not W.modulo_do_segmento(MODULO, "varejo")
    assert W.modulo_do_segmento("mooduo_fatura", "varejo")                      # sem restrição: vale para todos
    keys = {a["key"] for a in W.apps_do_segmento(W.apps_for({"mooduo_core"}), {**ctx, "company_id": 2})}
    assert "loja_roupas" not in keys and "vendas" in keys


def test_empresa_vestuario_ve_o_app_na_grade_e_em_apps(conn):
    with _empresa_do_admin_com(conn, "vestuario"):
        c = _cliente()
        try:
            assert 'data-app="loja_roupas"' in c.get("/").text
            assert MODULO in c.get("/modulos").text
            assert "Vestuário" in c.get("/").text                               # rótulo no seletor de empresas
        finally:
            c.__exit__(None, None, None)


@pytest.mark.parametrize("segmento", ["varejo", "restaurante", "servicos"])
def test_outros_segmentos_nao_veem_nem_entram(conn, segmento):
    with _empresa_do_admin_com(conn, segmento):
        c = _cliente()
        try:
            assert 'data-app="loja_roupas"' not in c.get("/").text
            assert MODULO not in c.get("/modulos").text
            assert c.get("/loja-roupas").status_code == 404
            r = c.post(f"/modulos/{MODULO}/instalar", follow_redirects=False)
            assert r.status_code == 404
        finally:
            c.__exit__(None, None, None)


def test_rotas_do_modulo_recusam_outro_segmento(conn, monkeypatch):
    """Quando o módulo ganhar telas, carregar_rotas põe a guarda de segmento em cada uma."""
    from mooduo.web import app as W

    router = APIRouter()

    @router.get("/loja-roupas/teste-guarda")
    def _tela():
        return PlainTextResponse("ok")

    mod = types.ModuleType("mooduo.web._teste_loja_guarda")
    mod.router = router
    monkeypatch.setitem(sys.modules, "mooduo.web._teste_loja_guarda", mod)
    monkeypatch.setitem(W.ROTAS_SOB_DEMANDA, MODULO, ["_teste_loja_guarda"])
    W.carregar_rotas(MODULO)
    for segmento, esperado in (("vestuario", 200), ("varejo", 404)):
        with _empresa_do_admin_com(conn, segmento):
            c = _cliente()
            try:
                assert c.get("/loja-roupas/teste-guarda").status_code == esperado
            finally:
                c.__exit__(None, None, None)
