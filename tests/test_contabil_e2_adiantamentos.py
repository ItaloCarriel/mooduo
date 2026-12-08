"""Etapa 3 do plano contábil (E2): adiantamentos fora do Ativo de caixa e do Livro de caixa. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import (assert_balanco_fecha, assert_idempotente, assert_partidas_fecham,
                                    assert_reversivel, rodar_sql)

PASTA = Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_financeiro"
MIG = PASTA / "migrations" / "0005_adiantamentos_tipo.sql"
REV = PASTA / "migrations_reverso" / "0005_reverso.sql"
ADIANT_CLIENTE = "2.1.01.002.001"
ADIANTAMENTOS = [f"1.1.02.004.00{n}" for n in range(2, 8)]
CONTAS_SQL = ("SELECT id, codigo, tipo, grupo_interno FROM fin_conta WHERE company_id IS NULL ORDER BY codigo")
DE, ATE = dt.date(2026, 1, 1), dt.date(2026, 12, 31)


def _lancar(env, data, *partidas):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": conta.id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for conta, d, c in partidas]})
    return F.lancar(env, mov)


def _total(doc, nome):
    return next(ln["valores"][0] for ln in doc["linhas"] if ln["classe"] == "total" and ln["nome"] == nome)


def _secao_de_cada_conta(doc) -> dict:
    """Código da conta → seção do balanço em que aparece."""
    secao, out = None, {}
    for ln in doc["linhas"]:
        if ln["classe"] == "total" and ln["nivel"] == 0 and ln["nome"] in ("Ativo", "Passivo", "Patrimônio líquido"):
            secao = ln["nome"]
        elif ln["classe"] == "conta" and ln.get("codigo"):
            out[ln["codigo"]] = secao
    return out


def _tipos_antigos(env):
    env.conn.execute("UPDATE fin_conta SET tipo='asset_cash', grupo_interno='ativo' "
                     "WHERE company_id IS NULL AND codigo = ANY(%s)", (ADIANTAMENTOS + [ADIANT_CLIENTE],))
    env.conn.execute("DROP TABLE IF EXISTS fin_mig_0005_bkp")


def test_banco_novo_nasce_com_os_tipos_certos(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)                                                         # (e)
        assert R.conta_por_codigo(env, ADIANT_CLIENTE).tipo == "liability_current"
        assert {R.conta_por_codigo(env, c).tipo for c in ADIANTAMENTOS + ["1.1.02.004.001"]} == {"asset_current"}
        padrao = {c: t for c, _n, t, _k in plano_padrao.CONTAS}
        assert padrao[ADIANT_CLIENTE] == "liability_current"


def test_adiantamentos_no_balanco_e_fora_do_caixa(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        conta = lambda c: R.conta_por_codigo(env, c)  # noqa: E731
        antes = REL.montar_balanco(env, DE, ATE)
        _lancar(env, dt.date(2026, 6, 1), (banco, "500", "0"), (conta(ADIANT_CLIENTE), "0", "500"))      # (a)
        depois = REL.montar_balanco(env, DE, ATE)
        assert _total(depois, "Passivo") - _total(antes, "Passivo") == D("500.00")
        assert _total(depois, "Ativo") - _total(antes, "Ativo") == D("500.00")
        _lancar(env, dt.date(2026, 6, 2), (conta("1.1.02.004.001"), "300", "0"), (banco, "0", "300"))    # (b)
        _lancar(env, dt.date(2026, 6, 3), (conta("1.1.02.004.007"), "200", "0"), (banco, "0", "200"))    # (c)
        bal = REL.montar_balanco(env, DE, ATE)
        secoes = _secao_de_cada_conta(bal)
        assert secoes[ADIANT_CLIENTE] == "Passivo"
        assert secoes["1.1.02.004.001"] == secoes["1.1.02.004.007"] == "Ativo"
        assert not any(c.startswith("2") and s == "Ativo" for c, s in secoes.items())                   # (d)
        assert_balanco_fecha(bal)
        caixa = REL.montar_caixa(env, DE, ATE)
        codigos = {lv["codigo"] for lv in caixa["livros"]}
        assert banco.codigo in codigos
        assert not codigos & {ADIANT_CLIENTE, "1.1.02.004.001", "1.1.02.004.007"}
        assert_partidas_fecham(env)


def test_migracao_idempotente_e_reversivel(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _tipos_antigos(env)
        assert_reversivel(env.conn, MIG, REV, [CONTAS_SQL])                                              # (f)
        assert_idempotente(env.conn, MIG, [CONTAS_SQL, "fin_mig_0005_bkp"])
        tipos = dict(env.conn.execute("SELECT codigo, tipo FROM fin_conta WHERE company_id IS NULL "
                                      "AND codigo = ANY(%s)", (ADIANTAMENTOS + [ADIANT_CLIENTE],)).fetchall())
        assert tipos[ADIANT_CLIENTE] == "liability_current"
        assert {tipos[c] for c in ADIANTAMENTOS} == {"asset_current"}


def test_adiantamento_de_cliente_devedor_nao_e_movido(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _tipos_antigos(env)
        banco = F.conta(env, "banco")
        _lancar(env, dt.date(2026, 6, 5), (R.conta_por_codigo(env, ADIANT_CLIENTE), "90", "0"), (banco, "0", "90"))
        avisos = []
        env.conn.add_notice_handler(lambda d: avisos.append(d.message_primary))
        rodar_sql(env.conn, MIG)
        assert R.conta_por_codigo(env, ADIANT_CLIENTE).tipo == "asset_cash"
        assert any(ADIANT_CLIENTE in a and "devedor" in a for a in avisos)
        assert R.conta_por_codigo(env, "1.1.02.004.002").tipo == "asset_current"


def test_comando_tipos_corrige_copia_da_empresa(make_env):
    from argparse import Namespace

    from mooduo.addons.mooduo_financeiro.comandos import _tipos

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        copia = env["fin.conta"].create({"codigo": "1.1.02.004.003", "nome": "ADIANT. (CÓPIA EXEMPLO)",
                                         "tipo": "asset_cash"})
        assert [m["codigo"] for m in _tipos(env, env.company_id, Namespace(aplicar=False, por=None))["mudadas"]] \
            == ["1.1.02.004.003"]
        _tipos(env, env.company_id, Namespace(aplicar=True, por="contador"))
        assert env["fin.conta"].browse([copia.id]).tipo == "asset_current"
