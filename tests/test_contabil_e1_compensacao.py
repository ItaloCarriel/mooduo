"""Etapa 2 do plano contábil (E1): contas de compensação fora do Balanço. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import (assert_balancete_fecha, assert_balanco_fecha, assert_idempotente,
                                    assert_partidas_fecham, assert_reversivel, rodar_sql)

PASTA = Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_financeiro"
MIG = PASTA / "migrations" / "0004_compensacao_fora_balanco.sql"
REV = PASTA / "migrations_reverso" / "0004_reverso.sql"
REMESSA, RETORNO = "1.5.01.001.001", "2.6.01.001.001"
OUTROS = "1.1.02.005.002"
CONTAS_SQL = ("SELECT id, codigo, tipo, grupo_interno, traz_saldo_inicial, conciliavel FROM fin_conta "
              "WHERE company_id IS NULL ORDER BY codigo")


def _conta(env, codigo):
    return R.conta_por_codigo(env, codigo)


def _rascunho(env, data, *partidas):
    return env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": _conta(env, cod).id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for cod, d, c in partidas]})


def _lancar(env, data, *partidas):
    return F.lancar(env, _rascunho(env, data, *partidas))


def _linha(doc, codigo):
    return next((ln for ln in doc["linhas"] if ln["classe"] == "conta" and ln["codigo"] == codigo), None)


def _total(doc, nome):
    return next(ln["valores"] for ln in doc["linhas"] if ln["classe"] == "total" and ln["nome"] == nome)


def _tipo_antigo(env):
    """Banco antigo: as duas contas compartilhadas ainda no Balanço, como antes da migração."""
    env.conn.execute("UPDATE fin_conta SET tipo='asset_current', grupo_interno='ativo', traz_saldo_inicial=true, "
                     "conciliavel=false WHERE company_id IS NULL AND codigo=%s", (REMESSA,))
    env.conn.execute("UPDATE fin_conta SET tipo='liability_current', grupo_interno='passivo', traz_saldo_inicial=true, "
                     "conciliavel=false WHERE company_id IS NULL AND codigo=%s", (RETORNO,))
    env.conn.execute("DROP TABLE IF EXISTS fin_mig_0004_bkp")


def test_banco_novo_ja_nasce_com_compensacao_fora(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        for cod in (REMESSA, RETORNO):
            c = _conta(env, cod)
            assert (c.tipo, c.grupo_interno, c.traz_saldo_inicial, c.conciliavel) == ("off_balance", "fora", True, False)


def test_compensacao_nao_muda_o_balanco_e_vai_para_quadro_proprio(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        de, ate = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
        _lancar(env, dt.date(2026, 6, 1), (OUTROS, "300", "0"), ("3.1.01.001.001", "0", "300"))
        antes = REL.montar_balanco(env, de, ate)
        _lancar(env, dt.date(2026, 6, 2), (REMESSA, "1000", "0"), (RETORNO, "0", "1000"))
        depois = REL.montar_balanco(env, de, ate)
        assert _total(depois, "Ativo") == _total(antes, "Ativo")                       # (a)
        assert _total(depois, "Passivo") == _total(antes, "Passivo")
        assert not any(ln.get("codigo") in (REMESSA, RETORNO) for ln in depois["linhas"])
        assert_balanco_fecha(depois)
        bal = REL.montar_balancete(env, de, ate)                                         # (b)
        assert _total(bal, "Total das contas de compensação")[1:3] == [D("1000.00"), D("1000.00")]
        assert _total(bal, "Total do período")[1:3] == [D("300.00"), D("300.00")]
        assert _linha(bal, REMESSA)["quadro"] == "compensacao"
        assert_balancete_fecha(bal)
        jan = REL.montar_balancete(env, dt.date(2027, 1, 1), dt.date(2027, 1, 31))        # (d) traz o saldo
        assert _linha(jan, REMESSA)["valores"][0] == D("1000.00")
        assert_partidas_fecham(env)


def test_lancamento_misto_grava_rascunho_e_recusa_a_confirmacao(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        mov = _rascunho(env, dt.date(2026, 6, 3), (REMESSA, "50", "0"), (OUTROS, "0", "50"))     # (c)
        assert mov.estado == "rascunho"
        with pytest.raises(F.FaturaErro, match="só contas de compensação"):
            F.lancar(env, mov)
        assert env["fin.movimento"].browse([mov.id]).estado == "rascunho"


def test_conta_de_compensacao_conciliavel_e_recusada(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="compensação"):                                   # (e)
            env["fin.conta"].create({"codigo": "1.5.01.001.009", "nome": "EXEMPLO", "tipo": "off_balance",
                                     "conciliavel": True})


def test_migracao_poupa_conta_com_lancamento_misto(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _tipo_antigo(env)
        mov = _lancar(env, dt.date(2026, 6, 4), (OUTROS, "80", "0"), ("3.1.01.001.001", "0", "80"))
        env.conn.execute("UPDATE fin_movimento_linha SET conta_id=%s WHERE movimento_id=%s AND debito > 0",
                         (_conta(env, REMESSA).id, mov.id))
        avisos = []
        env.conn.add_notice_handler(lambda d: avisos.append(d.message_primary))
        rodar_sql(env.conn, MIG)                                                                  # (f)
        tipos = dict(env.conn.execute("SELECT codigo, tipo FROM fin_conta WHERE company_id IS NULL "
                                      "AND codigo IN (%s, %s)", (REMESSA, RETORNO)).fetchall())
        assert tipos == {REMESSA: "asset_current", RETORNO: "off_balance"}
        assert any(REMESSA in a and "misto" in a for a in avisos)


def test_migracao_idempotente_e_reversivel(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _tipo_antigo(env)
        assert_reversivel(env.conn, MIG, REV, [CONTAS_SQL])                                      # (g)
        assert_idempotente(env.conn, MIG, [CONTAS_SQL, "fin_mig_0004_bkp"])
        assert dict(env.conn.execute(
            "SELECT codigo, tipo FROM fin_conta WHERE company_id IS NULL AND codigo IN (%s, %s)",
            (REMESSA, RETORNO)).fetchall()) == {REMESSA: "off_balance", RETORNO: "off_balance"}


def test_comando_tipos_corrige_copia_da_empresa(make_env):
    from argparse import Namespace

    from mooduo.addons.mooduo_financeiro.comandos import _tipos

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        copia = env["fin.conta"].create({"codigo": REMESSA, "nome": "REMESSA (CÓPIA EXEMPLO)", "tipo": "asset_current"})
        sim = _tipos(env, env.company_id, Namespace(aplicar=False, por=None))
        assert [m["codigo"] for m in sim["mudadas"]] == [REMESSA]
        assert env["fin.conta"].browse([copia.id]).tipo == "asset_current"                   # simulação não grava
        feito = _tipos(env, env.company_id, Namespace(aplicar=True, por="contador"))
        assert feito["aplicado"] and env["fin.conta"].browse([copia.id]).tipo == "off_balance"
        assert _tipos(env, env.company_id, Namespace(aplicar=False, por=None))["mudadas"] == []
