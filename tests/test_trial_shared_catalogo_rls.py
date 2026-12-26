"""Matriz de acesso ao catálogo real em PostgreSQL, sem dados externos."""
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from mooduo import trial_shared as T
from mooduo.orm import Environment
from mooduo.security import hash_password
from tests.qa_helpers import _admin


def test_catalogo_trial_sem_globais_ou_compartilhamento(conn, companies, monkeypatch):
    a, b = companies["A"], companies["B"]
    ua, ub, normal = uuid4(), uuid4(), uuid4()
    ids = [ua, ub, normal]
    with _admin() as adm:
        agora = adm.execute("SELECT statement_timestamp()").fetchone()[0]
        for u, c, trial in ((ua, a, True), (ub, b, True), (normal, b, False)):
            adm.execute("""INSERT INTO core_user(id,login,nome,password_hash,company_id,trial_controlado)
                           VALUES (%s,%s,'QA',%s,%s,%s)""",
                        (u, "qa-" + u.hex, hash_password("senha-ficticia-qa"), c, trial))
            adm.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (u, c))
            if trial:
                adm.execute("""INSERT INTO core_trial_grant
                    (request_id,user_id,company_id,modulos,estado,inicio,expira)
                    VALUES (%s,%s,%s,ARRAY['mooduo_pos_retail'],'ativo',%s,%s)""",
                            (uuid4(), u, c, agora, agora + T.DURACAO))
    monkeypatch.setenv(T.FLAG, "1")
    try:
        with conn.transaction(force_rollback=True):
            def contexto(u, c, cs):
                Environment(conn, user_id=u, company_id=c, company_ids=cs).apply_db_context()

            contexto(None, a, [a, b])
            for tabela, modelo in (("core_produto", "core.produto"), ("core_parceiro", "core.parceiro")):
                # SQL fixo por tabela, dados criados nesta transação e desfeitos no fim.
                pa, pb, global_ = uuid4(), uuid4(), uuid4()
                registros = [pa, pb, global_]
                if tabela == "core_produto":
                    inserir = """INSERT INTO core_produto (id,company_id,sku,nome,hlc)
                                 VALUES (%s,%s,%s,'QA fictício','qa')"""
                else:
                    inserir = """INSERT INTO core_parceiro (id,company_id,nome,hlc)
                                 VALUES (%s,%s,%s,'qa')"""
                for pid, cid in ((pa, a), (pb, b), (global_, None)):
                    conn.execute(inserir, (pid, cid, "qa-" + pid.hex))
                for pid, cid in ((pa, b), (pb, a)):
                    conn.execute("""INSERT INTO core_compartilhamento (model,record_id,company_id)
                                    VALUES (%s,%s,%s)""", (modelo, pid, cid))

                def visiveis(tabela=tabela, registros=registros):
                    return {r[0] for r in conn.execute(
                        f"SELECT id FROM {tabela} WHERE id=ANY(%s)", (registros,)).fetchall()}

                contexto(normal, b, [b])
                assert visiveis() == set(registros)  # política anterior preservada
                contexto(ua, a, [a])
                assert visiveis() == {pa}
                assert conn.execute(f"UPDATE {tabela} SET nome='QA' WHERE id=%s", (pa,)).rowcount == 1
                assert conn.execute(f"UPDATE {tabela} SET nome='QA' WHERE id=%s", (pb,)).rowcount == 0
                assert conn.execute(f"DELETE FROM {tabela} WHERE id=%s", (global_,)).rowcount == 0
                for cid in (None, b):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(inserir, (uuid4(), cid, "qa-" + uuid4().hex))
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(f"UPDATE {tabela} SET company_id=%s WHERE id=%s", (cid, pa))
                # Não basta adulterar empresa permitida ou o GUC de trial.
                conn.execute("SELECT set_config('mooduo.allowed_company_ids',%s,true)", ("{" + str(a) + "," + str(b) + "}",))
                assert visiveis() == set()
                contexto(ua, a, [a])
                conn.execute("SELECT set_config('mooduo.trial_company_id',%s,true)", (str(b),))
                assert visiveis() == set()
                contexto(ub, b, [b])
                assert visiveis() == {pb}
                # Sem ator, mas com contexto trial residual, falhar fechado.
                conn.execute("SELECT set_config('mooduo.user_id','',true)")
                assert visiveis() == set()
                contexto(None, a, [a, b])
                assert visiveis() == set(registros)
                conn.execute("SELECT set_config('mooduo.user_id',%s,true)", (str(uuid4()),))
                assert visiveis() == set()
                # Mesmo com contexto previamente válido, o prazo é conferido no SQL.
                contexto(ua, a, [a])
                with _admin() as adm:
                    antes = agora - T.DURACAO - timedelta(seconds=1)
                    adm.execute("UPDATE core_trial_grant SET inicio=%s,expira=%s WHERE user_id=%s",
                                (antes, antes + T.DURACAO, ua))
                assert visiveis() == set()
                contexto(ub, b, [b])
                assert visiveis() == {pb}
                with _admin() as adm:
                    adm.execute("UPDATE core_trial_grant SET inicio=%s,expira=%s WHERE user_id=%s",
                                (agora, agora + T.DURACAO, ua))
                contexto(None, a, [a, b])
    finally:
        monkeypatch.delenv(T.FLAG, raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_trial_grant WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user_company WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user WHERE id=ANY(%s)", (ids,))
