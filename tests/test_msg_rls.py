"""M0 — RLS por empresa nas tabelas de mensagens (por ORM e por SQL direto)."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_mensagens import atividades as AT
from mooduo.addons.mooduo_mensagens import servico as M
from tests.msg_helpers import os_, png

TABELAS = ["msg_fio", "msg_mensagem", "msg_seguidor", "msg_notificacao", "msg_arquivo", "msg_anexo", "msg_plano",
           "msg_plano_passo", "msg_plano_execucao", "msg_atividade"]


def test_tabelas_com_rls_forcado(conn):
    rows = dict((r[0], (r[1], r[2])) for r in conn.execute(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(%s)",
        (TABELAS + ["msg_subtipo", "msg_atividade_tipo"],)).fetchall())
    assert all(rows.get(t) == (True, True) for t in TABELAS + ["msg_subtipo", "msg_atividade_tipo"]), rows


def _contar(conn, tabela, empresas) -> int:
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                 ("{" + ",".join(str(c) for c in empresas) + "}",))
    return conn.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608 — nome fixo do teste


def test_empresa_a_nao_le_b_nem_por_sql(make_env, companies):
    with make_env("A", allowed="AB") as env:
        envA = env.with_company(companies["A"])
        envA.company_ids = (companies["A"],)
        envA.apply_db_context()
        o = os_(envA)
        M.nota(envA, "svc.ordem", o.id, "Nota da empresa A", anexos=[("foto.png", png(b"A"))])
        from tests.msg_helpers import usuario
        AT.agendar(envA, "svc.ordem", o.id, "ligar", responsavel_id=usuario(envA, "resp.rls", companies["A"]))
        base = {t: _contar(env.conn, t, [companies["A"]]) for t in ("msg_fio", "msg_mensagem", "msg_anexo",
                                                                     "msg_arquivo", "msg_atividade")}
        assert all(v >= 1 for v in base.values()), base
        for t in base:
            assert _contar(env.conn, f"{t} WHERE company_id = '{companies['A']}'", [companies["B"]]) == 0, t  # SQL com a B: nada da A
        envB = env.with_company(companies["B"])
        envB.company_ids = (companies["B"],)
        envB.apply_db_context()
        from mooduo.orm import Filter
        assert envB["msg.mensagem"].search_count(Filter.eq("company_id", companies["A"])) == 0  # ORM com a empresa B: nada da A
        from mooduo.orm import AccessError
        with pytest.raises(AccessError):
            M.mensagens(envB, "svc.ordem", o.id)                             # nem pelo registro pai
        # gravar em nome da outra empresa é barrado pelo banco
        import psycopg
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with env.conn.transaction():
                env.conn.execute(
                    "INSERT INTO msg_fio (id, company_id, modelo, registro_id) VALUES (gen_random_uuid(), %s, 'svc.ordem', %s)",
                    (companies["A"], o.id))


def test_tipos_padrao_valem_para_todas_e_os_da_empresa_so_para_ela(make_env, companies):
    with make_env("A") as env:
        padrao_a = _contar(env.conn, "msg_atividade_tipo WHERE company_id IS NULL", [companies["A"]])
        assert padrao_a >= 5
        assert padrao_a == _contar(env.conn, "msg_atividade_tipo WHERE company_id IS NULL", [companies["B"]])
        env.apply_db_context()
        env["msg.atividade_tipo"].create({"nome": "Só da A"})
        assert _contar(env.conn, "msg_atividade_tipo WHERE nome = 'Só da A'", [companies["A"]]) == 1
        assert _contar(env.conn, "msg_atividade_tipo WHERE nome = 'Só da A'", [companies["B"]]) == 0
