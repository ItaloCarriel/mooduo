"""Etapa 4 do plano contábil (E3): imobilizado, depreciação e intangível fora do Realizável a LP. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from argparse import Namespace
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import models as M
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import (assert_balanco_fecha, assert_idempotente, assert_partidas_fecham,
                                    assert_reversivel, dump, rodar_sql)

PASTA = Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_financeiro"
MIG = PASTA / "migrations" / "0006_ativo_nao_circulante.sql"
REV = PASTA / "migrations_reverso" / "0006_reverso.sql"
DEPRECIACOES = [f"1.2.1.004.00{n}" for n in range(1, 8)]
IMOB = ("1.2.01.003", "1.2.01.004", "1.2.01.005", "1.2.01.006")
GRUPOS_SQL = ("SELECT id, prefixo_inicial, prefixo_final, grupo_pai_id FROM fin_grupo_conta "
              "WHERE company_id IS NULL ORDER BY id")
CONTAS_SQL = "SELECT id, codigo, tipo, grupo_id FROM fin_conta WHERE company_id IS NULL ORDER BY id"
# Retrato por código (os ids do grupo novo diferem entre semeadura e migração; o resultado não).
POR_CODIGO = [
    """SELECT g.prefixo_inicial, g.prefixo_final, g.nome, p.prefixo_inicial
         FROM fin_grupo_conta g LEFT JOIN fin_grupo_conta p ON p.id = g.grupo_pai_id
        WHERE g.company_id IS NULL AND g.deleted_at IS NULL ORDER BY 1""",
    """SELECT c.codigo, c.tipo, g.prefixo_inicial FROM fin_conta c LEFT JOIN fin_grupo_conta g ON g.id = c.grupo_id
        WHERE c.company_id IS NULL ORDER BY 1""",
]


def _grupo(env, prefixo):
    row = env.conn.execute("SELECT id FROM fin_grupo_conta WHERE company_id IS NULL AND deleted_at IS NULL "
                           "AND prefixo_inicial = %s", (prefixo,)).fetchone()
    return row[0] if row else None


def _estado_antigo(env):
    """O banco como era antes da 0006: RLP de 1.2.01 a 1.2.01, sem o grupo 1.2.1.004, tipos antigos."""
    rlp, anc = _grupo(env, "1.2.01.00"), _grupo(env, "1.2")
    env.conn.execute("UPDATE fin_grupo_conta SET prefixo_inicial='1.2.01', prefixo_final='1.2.01' WHERE id=%s", (rlp,))
    env.conn.execute("UPDATE fin_grupo_conta SET grupo_pai_id=%s WHERE company_id IS NULL AND prefixo_inicial = ANY(%s)",
                     (rlp, list(IMOB)))
    env.conn.execute("UPDATE fin_conta SET grupo_id=%s, tipo='asset_non_current' "
                     "WHERE company_id IS NULL AND codigo LIKE '1.2.1.004.%%'", (anc,))
    env.conn.execute("DELETE FROM fin_grupo_conta WHERE company_id IS NULL AND prefixo_inicial='1.2.1.004'")
    env.conn.execute("DROP TABLE IF EXISTS fin_mig_0006_bkp")
    env.conn.execute("DROP TABLE IF EXISTS fin_conta_versao")


def _grupo_da_conta(env, codigo):
    return env.conn.execute("SELECT grupo_id FROM fin_conta WHERE company_id IS NULL AND codigo=%s", (codigo,)).fetchone()[0]


def _pai(env, grupo_id):
    return env.conn.execute("SELECT grupo_pai_id FROM fin_grupo_conta WHERE id=%s", (grupo_id,)).fetchone()[0]


def _lancar(env, data, *partidas):
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": data, "linha_ids": [
        ("create", {"conta_id": conta.id, "nome": "EXEMPLO", "debito": D(d), "credito": D(c)})
        for conta, d, c in partidas]})
    return F.lancar(env, mov)


def _pais(env):
    return dump(env.conn, [GRUPOS_SQL, CONTAS_SQL])


def test_grupos_depois_do_sql_e_reclassificar_nao_muda_nada(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _estado_antigo(env)
        codigos = env.conn.execute("SELECT codigo FROM fin_conta ORDER BY id").fetchall()
        visiveis = env.conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0]
        rodar_sql(env.conn, MIG)
        # o cabeçalho da migração abre todas as empresas; volta à visão do teste para comparar
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", (visiveis,))
        rlp, anc, dep = _grupo(env, "1.2.01.00"), _grupo(env, "1.2"), _grupo(env, "1.2.1.004")
        assert _grupo_da_conta(env, "1.2.01.001.001") == _grupo(env, "1.2.01.001")                  # (a)
        assert _pai(env, _grupo(env, "1.2.01.001")) == rlp
        assert _grupo_da_conta(env, "1.2.01.003.003") == _grupo(env, "1.2.01.003")
        assert _pai(env, _grupo(env, "1.2.01.003")) == anc
        assert _grupo_da_conta(env, "1.2.1.004.003") == dep and _pai(env, dep) == anc
        tipos = env.conn.execute("SELECT DISTINCT tipo FROM fin_conta WHERE company_id IS NULL "
                                 "AND codigo = ANY(%s)", (DEPRECIACOES,)).fetchall()
        assert tipos == [("asset_fixed",)]
        antes = _pais(env)
        M.reclassificar(env)
        assert _pais(env) == antes, "reclassificar mudou pai ou grupo depois do SQL"
        assert env.conn.execute("SELECT codigo FROM fin_conta ORDER BY id").fetchall() == codigos             # (d)


def test_banco_novo_nasce_igual_ao_migrado(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)                                                                    # (b)
        novo = dump(env.conn, POR_CODIGO)
        _estado_antigo(env)
        assert dump(env.conn, POR_CODIGO) != novo
        rodar_sql(env.conn, MIG)
        assert dump(env.conn, POR_CODIGO) == novo
        padrao = {c: t for c, _n, t, _k in plano_padrao.CONTAS}
        assert {padrao[c] for c in DEPRECIACOES} == {"asset_fixed"}
        assert ("1.2.01.00", "ATIVO REALIZÁVEL A LONGO PRAZO", "1.2.01.002") in plano_padrao.GRUPOS


def test_maquina_e_depreciacao_no_balanco(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        R.semear_empresa(env)
        banco = F.conta(env, "banco")
        regra_antes = R.conta_da_regra(env, "depreciacao", "credito")
        maquina = R.conta_por_codigo(env, "1.2.01.003.003")
        _lancar(env, dt.date(2026, 3, 1), (maquina, "10000", "0"), (banco, "0", "10000"))           # (c)
        _lancar(env, dt.date(2026, 3, 31), (R.conta_da_regra(env, "depreciacao", "debito"), "1000", "0"),
                (regra_antes, "0", "1000"))
        bal = REL.montar_balanco(env, dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        grupos = {ln["codigo"]: ln for ln in bal["linhas"] if ln["classe"] == "grupo"}
        assert grupos["1.2"]["valores"] == [D("9000.00")]
        assert grupos["1.2.01.003"]["valores"] == [D("10000.00")]
        assert abs(grupos["1.2.1.004"]["valores"][0]) == D("1000.00")
        assert grupos["1.2.01.003"]["nivel"] == grupos["1.2.1.004"]["nivel"] == grupos["1.2"]["nivel"] + 1
        assert "1.2.01.00" not in grupos and "1.2.01" not in grupos                                  # fora do RLP
        assert_balanco_fecha(bal)
        assert_partidas_fecham(env)
        R.limpar_cache(env)
        assert R.conta_da_regra(env, "depreciacao", "credito").id == regra_antes.id                   # (e)
        assert regra_antes.codigo == "1.2.1.004.003"


def test_versao_da_conta(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        abertas = env.conn.execute(
            """SELECT c.id, count(v.id) FROM fin_conta c
                 LEFT JOIN fin_conta_versao v ON v.conta_id = c.id AND v.valido_ate IS NULL
                GROUP BY c.id HAVING count(v.id) <> 1""").fetchall()
        assert abertas == []                                                                          # (f)
        conta = env["fin.conta"].create({"codigo": "1.1.02.005.901", "nome": "EXEMPLO", "tipo": "asset_current"})
        ontem, hoje = dt.date(2026, 5, 9), dt.date(2026, 5, 10)
        env.conn.execute("UPDATE fin_conta_versao SET valido_de=%s WHERE conta_id=%s", (ontem - dt.timedelta(days=30),
                                                                                         conta.id))
        conta.write({"nome": "EXEMPLO RENOMEADA"})          # o gancho grava com a data de hoje
        M.versionar(env, [conta.id])                         # nada muda: já está igual
        vs = env.conn.execute("SELECT nome, tipo, valido_de, valido_ate, motivo FROM fin_conta_versao "
                              "WHERE conta_id=%s ORDER BY valido_de", (conta.id,)).fetchall()
        assert len(vs) == 2 and vs[0][0] == "EXEMPLO" and vs[1][0] == "EXEMPLO RENOMEADA"
        assert vs[1][3] is None and vs[0][3] == vs[1][2] - dt.timedelta(days=1)
        # tipo, numa data controlada
        env.conn.execute("UPDATE fin_conta SET tipo='asset_non_current' WHERE id=%s", (conta.id,))
        env.conn.execute("UPDATE fin_conta_versao SET valido_de=%s WHERE conta_id=%s AND valido_ate IS NULL",
                         (ontem, conta.id))
        assert M.versionar(env, [conta.id], hoje=hoje) == 1
        aberta = env.conn.execute("SELECT tipo, valido_de FROM fin_conta_versao WHERE conta_id=%s "
                                  "AND valido_ate IS NULL", (conta.id,)).fetchone()
        assert aberta == ("asset_non_current", hoje)
        fechada = env.conn.execute("SELECT valido_ate FROM fin_conta_versao WHERE conta_id=%s AND valido_de=%s",
                                   (conta.id, ontem)).fetchone()
        assert fechada == (ontem,)
        # no mesmo dia só atualiza a versão de hoje
        env.conn.execute("UPDATE fin_conta SET nome='EXEMPLO 3' WHERE id=%s", (conta.id,))
        M.versionar(env, [conta.id], hoje=hoje)
        assert env.conn.execute("SELECT count(*) FROM fin_conta_versao WHERE conta_id=%s",
                                (conta.id,)).fetchone()[0] == 3


def test_nota_de_reclassificacao_e_totais(make_env):
    from tests.test_qa_relatorios_web import W

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        _lancar(env, dt.date(2025, 6, 1), (R.conta_por_codigo(env, "1.2.01.003.001"), "8000", "0"), (banco, "0", "8000"))
        _lancar(env, dt.date(2025, 12, 31), (R.conta_por_codigo(env, "5.1.01.001.051"), "800", "0"),
                (R.conta_por_codigo(env, "1.2.1.004.001"), "0", "800"))
        _estado_antigo(env)
        de, ate = dt.date(2025, 1, 1), dt.date(2025, 12, 31)
        totais = lambda d: [(ln["nome"], ln["valores"]) for ln in d["linhas"] if ln["classe"] == "total"]  # noqa: E731
        antes = REL.montar_balanco(env, de, ate)
        assert antes["nota_reclassificacao"] is None
        rodar_sql(env.conn, MIG)                                                                     # (g)
        depois = REL.montar_balanco(env, de, ate)
        assert totais(depois) == totais(antes)
        assert_balanco_fecha(depois)
        for doc in (depois, REL.montar_balanco(env, dt.date(2027, 1, 1), dt.date(2027, 12, 31))):
            assert doc["nota_reclassificacao"] and "CPC 26 (R1), §41" in doc["nota_reclassificacao"]
        tela = W.templates.env.from_string('{% import "_fin_folha.html" as folha with context %}'
                                           '{{ folha.arvore(doc, f, "EXEMPLO") }}').render(
            doc=depois, f=SimpleNamespace(rascunho=False, diarios=[]))
        assert "Reclassificação para fins de comparação" in tela
        pdf = W.templates.get_template("financeiro_relatorio_pdf.html").render(
            doc=depois, cor="#336699", tinta="#ffffff", empresa="EXEMPLO")
        assert "Reclassificação para fins de comparação" in pdf


def test_migracao_idempotente_e_reversivel(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _estado_antigo(env)
        assert_reversivel(env.conn, MIG, REV, [GRUPOS_SQL, CONTAS_SQL])                              # (i)
        assert env.conn.execute("SELECT to_regclass('fin_conta_versao')").fetchone()[0] is None
        assert_idempotente(env.conn, MIG, [GRUPOS_SQL, CONTAS_SQL, "fin_mig_0006_bkp",
                                           "SELECT conta_id, codigo, valido_de FROM fin_conta_versao ORDER BY 1"])


def test_comando_reagrupar_simula_e_aplica(make_env):
    from mooduo.addons.mooduo_financeiro.comandos import _reagrupar

    with make_env("A") as env:
        plano_padrao.aplicar(env)
        cid = env.company_id
        rlp = env["fin.grupo_conta"].create({"nome": "RLP (CÓPIA EXEMPLO)", "prefixo_inicial": "1.2.01"})
        imob = env["fin.grupo_conta"].create({"nome": "IMOB (CÓPIA EXEMPLO)", "prefixo_inicial": "1.2.01.003"})
        assert _pai(env, imob.id) == rlp.id
        sim = _reagrupar(env, cid, Namespace(aplicar=False, por=None))
        assert sim["faixas_ajustadas"] == [str(rlp.id)] and str(imob.id) in sim["grupos_com_pai_novo"]
        faixa = "SELECT prefixo_inicial, prefixo_final FROM fin_grupo_conta WHERE id=%s"
        assert env.conn.execute(faixa, (rlp.id,)).fetchone() == ("1.2.01", "1.2.01")                # só simulou
        assert _pai(env, imob.id) == rlp.id
        _reagrupar(env, cid, Namespace(aplicar=True, por="contador"))
        assert env.conn.execute(faixa, (rlp.id,)).fetchone() == ("1.2.01.00", "1.2.01.002")
        assert _pai(env, imob.id) != rlp.id
