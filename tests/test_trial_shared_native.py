"""Prova PG do grant persistido e do contexto de ORM (ainda não RLS dos dados)."""
from datetime import timedelta
from uuid import uuid4

import pytest

from mooduo import trial_shared as T
from mooduo.orm import AccessError, Environment


def test_trial_compartilhado_grant_contexto_e_expiracao(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        cid, outro = companies["A"], companies["B"]
        uid = env["core.user"].create({"nome": "Avaliação QA", "login": "trial-" + uuid4().hex,
                                        "company_id": cid, "company_ids": [cid],
                                        "nova_senha": "senha-ficticia-qa"}).id
        normal = env["core.user"].create({"nome": "Usuário QA", "login": "normal-" + uuid4().hex,
                                           "company_id": outro, "company_ids": [outro],
                                           "nova_senha": "outra-senha-ficticia"}).id
        agora = env.conn.execute("SELECT statement_timestamp()").fetchone()[0]
        env.conn.execute("UPDATE core_user SET trial_controlado=true WHERE id=%s", (uid,))
        monkeypatch.setenv(T.FLAG, "1")
        with pytest.raises(AccessError):
            T.ler(env.conn, uid)
        env.conn.execute("""INSERT INTO core_trial_grant(request_id,user_id,company_id,modulos,estado,inicio,expira)
                         VALUES (%s,%s,%s,%s,'ativo',%s,%s)""",
                         (uuid4(), uid, cid, ["mooduo_pos_retail"], agora, agora + T.DURACAO))
        assert T.ler(env.conn, uid).empresa == cid
        assert T.ler(env.conn, normal) is None
        e = Environment(env.conn, user_id=uid, company_id=cid, company_ids=[cid], node_id=env.node_id)
        e.apply_db_context()
        assert env.conn.execute("SELECT current_setting('mooduo.trial_company_id')").fetchone()[0] == str(cid)
        for empresa, visiveis in ((cid, [cid, outro]), (outro, [outro])):
            with pytest.raises(AccessError):
                Environment(env.conn, user_id=uid, company_id=empresa, company_ids=visiveis).apply_db_context()
        e2 = Environment(env.conn, user_id=normal, company_id=outro, company_ids=[outro], node_id=env.node_id)
        e2.apply_db_context()
        assert env.conn.execute("SELECT current_setting('mooduo.trial_company_id')").fetchone()[0] == ""
        env.conn.execute("UPDATE core_trial_grant SET inicio=%s, expira=%s WHERE user_id=%s",
                         (agora - T.DURACAO - timedelta(seconds=1), agora - timedelta(seconds=1), uid))
        with pytest.raises(AccessError):
            e.apply_db_context()
        e2.apply_db_context()
