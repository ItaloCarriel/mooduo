"""Disputa da mesma série em duas conexões do banco exclusivo da suíte."""
from uuid import uuid4

import pytest
from psycopg.errors import LockNotAvailable

from mooduo import db
from mooduo.orm import Environment
from mooduo.addons.mooduo_fiscal_br import faturamento as F


def test_numero_brinde_usa_trava_do_emissor_comum(make_env):
    with make_env("A") as env:
        cid = env.company_id
    serie = 876

    def ambiente(conn):
        e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid])
        e.apply_db_context()
        return e

    def gravar_normal(conn, numero):
        conn.execute("INSERT INTO fiscal_emitido(id,company_id,documento,chave,ambiente,serie,numero) "
                     "VALUES(%s,%s,'nfe',%s,2,%s,%s)", (uuid4(), cid, uuid4().hex, serie, numero))

    with db.connect() as c1, c1.transaction(force_rollback=True):
        e1 = ambiente(c1)
        n = F.proximo_numero(e1, "nfe", serie)
        with db.connect() as c2, c2.transaction(force_rollback=True):
            ambiente(c2)
            with pytest.raises(LockNotAvailable), c2.transaction():
                c2.execute("SELECT fiscal_brinde_travar_serie(%s,%s)", (cid, serie))
            with pytest.raises(LockNotAvailable), c2.transaction():
                gravar_normal(c2, n)
    with db.connect() as c1, c1.transaction(force_rollback=True):
        ambiente(c1)
        c1.execute("SELECT fiscal_brinde_travar_serie(%s,%s)", (cid, serie))
        with db.connect() as c2, c2.transaction(force_rollback=True):
            ambiente(c2)
            with pytest.raises(LockNotAvailable), c2.transaction():
                gravar_normal(c2, n)
