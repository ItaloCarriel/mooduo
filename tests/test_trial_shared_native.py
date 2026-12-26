"""Prova PG de autorização, fronteira de metadados e contexto (não RLS de dados)."""
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest

from mooduo import trial_shared as T
from mooduo.orm import AccessError, Environment
from mooduo.security import hash_password
from tests.qa_helpers import _admin


def test_trial_compartilhado_grant_contexto_e_expiracao(conn, companies, monkeypatch):
    cid, outro = companies["A"], companies["B"]
    uid, uid_b, normal = uuid4(), uuid4(), uuid4()
    ids = [uid, uid_b, normal]
    with _admin() as adm:
        agora = adm.execute("SELECT statement_timestamp()").fetchone()[0]
        for u, c, trial in ((uid, cid, True), (uid_b, outro, True), (normal, outro, False)):
            adm.execute("""INSERT INTO core_user(id,login,nome,password_hash,company_id,trial_controlado)
                           VALUES (%s,%s,'QA',%s,%s,%s)""",
                        (u, "qa-" + u.hex, hash_password("senha-ficticia-qa"), c, trial))
            adm.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (u, c))
    monkeypatch.setenv(T.FLAG, "1")
    try:
        with pytest.raises(AccessError):
            T.ler(conn, uid)
        with _admin() as adm:
            for u, c in ((uid, cid), (uid_b, outro)):
                adm.execute("""INSERT INTO core_trial_grant(request_id,user_id,company_id,modulos,estado,inicio,expira)
                               VALUES (%s,%s,%s,%s,'ativo',%s,%s)""",
                            (uuid4(), u, c, ["mooduo_pos_retail"], agora, agora + T.DURACAO))
        assert T.ler(conn, uid).empresa == cid
        assert T.ler(conn, uid_b).empresa == outro
        assert T.ler(conn, normal) is None
        assert conn.execute("SELECT count(*) FROM core_trial_grant").fetchone()[0] == 0
        with conn.transaction(force_rollback=True):
            e = Environment(conn, user_id=uid, company_id=cid, company_ids=[cid])
            e.apply_db_context()
            assert conn.execute("SELECT current_setting('mooduo.trial_company_id')").fetchone()[0] == str(cid)
            assert conn.execute("SELECT user_id FROM core_trial_grant").fetchall() == [(uid,)]
            # Reconsulta de outro ator não deixa a identidade do pool trocada.
            assert T.ler(conn, uid_b).empresa == outro
            assert conn.execute("SELECT current_setting('mooduo.user_id')").fetchone()[0] == str(uid)
            assert conn.execute("SELECT user_id FROM core_trial_grant").fetchall() == [(uid,)]
            assert conn.execute("UPDATE core_trial_grant SET estado='revogado' WHERE user_id=%s", (uid,)).rowcount == 0
            assert conn.execute("DELETE FROM core_trial_grant WHERE user_id=%s", (uid,)).rowcount == 0
            for sql, params in (
                ("INSERT INTO core_trial_grant(request_id,user_id,company_id,modulos,estado) "
                 "VALUES (%s,%s,%s,ARRAY['mooduo_pos_retail'],'preparando')", (uuid4(), normal, outro)),
                ("UPDATE core_user SET trial_controlado=false WHERE id=%s", (uid,)),
                ("UPDATE core_user SET trial_controlado=true WHERE id=%s", (normal,)),
                ("TRUNCATE core_trial_grant", ()),
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(sql, params)
            assert T.ler(conn, uid).empresa == cid
            for empresa, visiveis in ((cid, [cid, outro]), (outro, [outro])):
                with pytest.raises(AccessError):
                    Environment(conn, user_id=uid, company_id=empresa, company_ids=visiveis).apply_db_context()
            e2 = Environment(conn, user_id=normal, company_id=outro, company_ids=[outro])
            e2.apply_db_context()
            assert conn.execute("SELECT current_setting('mooduo.trial_company_id')").fetchone()[0] == ""
            assert conn.execute("SELECT count(*) FROM core_trial_grant").fetchone()[0] == 0
        with _admin() as adm:
            adm.execute("UPDATE core_trial_grant SET inicio=%s, expira=%s WHERE user_id=%s",
                        (agora - T.DURACAO - timedelta(seconds=1), agora - timedelta(seconds=1), uid))
        with conn.transaction(force_rollback=True):
            with pytest.raises(AccessError):
                e.apply_db_context()
            e2.apply_db_context()
            assert T.ler(conn, uid_b).empresa == outro
    finally:
        monkeypatch.delenv(T.FLAG, raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_trial_grant WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user_company WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user WHERE id=ANY(%s)", (ids,))
