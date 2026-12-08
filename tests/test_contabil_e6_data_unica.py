"""Etapa 8a do plano contábil (E6): data contábil única por lançamento novo. Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro import relatorios as REL
from tests.contabil_asserts import assert_balancete_fecha, assert_partidas_fecham

OUT, NOV = dt.date(2026, 10, 31), dt.date(2026, 11, 1)


def _datas(env, mov_id):
    return {r[0] for r in env.conn.execute("SELECT data FROM fin_movimento_linha WHERE movimento_id=%s", (mov_id,))}


def test_linhas_ficam_na_data_do_cabecalho(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, "1.1.02.005.002")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": NOV, "linha_ids": [
            ("create", {"conta_id": banco.id, "nome": "EXEMPLO", "debito": D("100"), "credito": D("0"), "data": OUT}),
            ("create", {"conta_id": receita.id, "nome": "EXEMPLO", "debito": D("0"), "credito": D("100")})]})
        assert _datas(env, mov.id) == {NOV}                       # rascunho: a linha segue o movimento
        # linha gravada por fora com outra data (como vinha de integrações antigas): o lançar alinha
        env.conn.execute("UPDATE fin_movimento_linha SET data=%s WHERE movimento_id=%s AND debito > 0", (OUT, mov.id))
        F.lancar(env, env["fin.movimento"].browse([mov.id]))
        assert _datas(env, mov.id) == {NOV}                                                          # (a)
        desequilibrados = env.conn.execute(
            """SELECT l.movimento_id, l.data FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
                WHERE m.estado = 'lancado' AND m.company_id = %s
                GROUP BY 1, 2 HAVING sum(l.debito) <> sum(l.credito)""", (env.company_id,)).fetchall()
        assert desequilibrados == []                                                                 # (b)
        divergentes = env.conn.execute(
            """SELECT count(*) FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
                WHERE m.id = %s AND l.data <> m.data""", (mov.id,)).fetchone()[0]
        assert divergentes == 0
        for de, ate in ((dt.date(2026, 10, 1), OUT), (NOV, dt.date(2026, 11, 30))):
            assert_balancete_fecha(REL.montar_balancete(env, de, ate))                               # (c)
        assert_partidas_fecham(env)


def test_mudar_data_do_rascunho_e_lancar(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        banco = F.conta(env, "banco")
        outra = R.conta_por_codigo(env, "1.1.02.005.002")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": OUT, "linha_ids": [
            ("create", {"conta_id": banco.id, "nome": "EXEMPLO", "debito": D("50"), "credito": D("0")}),
            ("create", {"conta_id": outra.id, "nome": "EXEMPLO", "debito": D("0"), "credito": D("50")})]})
        env["fin.movimento"].browse([mov.id]).write({"data": NOV})
        F.lancar(env, env["fin.movimento"].browse([mov.id]))
        assert _datas(env, mov.id) == {NOV}
