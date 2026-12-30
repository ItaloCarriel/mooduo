"""Synthetic PostgreSQL experiment; no provider or ERP ledger changes."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.orm import Environment
from tests import evolution_outbox_lab as L
from tests._banco_teste import e_banco_de_teste
from tests.msg_helpers import como, usuario
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401

DEST = "5569999990001"


@pytest.fixture()
def lab_schema(database, monkeypatch):
    monkeypatch.setenv("MOODUO_TEST_EVOLUTION_OUTBOX_LAB", "1")
    assert e_banco_de_teste(os.environ["MOODUO_DB_NAME"])
    migration = Path(__file__).with_name("fixtures") / "evolution_outbox_lab.sql"
    with _admin() as admin:
        assert e_banco_de_teste(admin.execute("SELECT current_database()").fetchone()[0])
        admin.execute(migration.read_text(), prepare=False)
        role = sql.Identifier(os.environ["MOODUO_TEST_DB_USER"])
        admin.execute(sql.SQL("GRANT USAGE ON SCHEMA wa_evo_outbox_lab TO {}").format(role))
        admin.execute(sql.SQL(
            "GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA wa_evo_outbox_lab TO {}").format(role))
        try:
            yield
        finally:
            admin.execute("DROP SCHEMA wa_evo_outbox_lab CASCADE")


def seed(env):
    L.escopo(env)
    aid, cv, cv2 = uuid4(), uuid4(), uuid4()
    env.conn.execute("INSERT INTO wa_evo_outbox_lab.conta VALUES(%s,%s,%s)", (env.company_id, aid, "f" * 64))
    for c, n in ((cv, DEST), (cv2, "5569999990002")):
        env.conn.execute(
            "INSERT INTO wa_evo_outbox_lab.conversa(company_id,conta_id,id,destino) VALUES(%s,%s,%s,%s)",
            (env.company_id, aid, c, n))
    return aid, cv, cv2


def anexo(dados=b"sintetico"):
    return M.preparar(dados, "text/plain", "arquivo.txt", "arquivo", confirmado=True)


def ack(dest=DEST):
    return {"key": {"id": "lab-synthetic", "fromMe": True, "remoteJid": dest + "@s.whatsapp.net"},
            "messageType": "documentMessage", "message": {"documentMessage": {"mimetype": "text/plain"}}}


def test_scope_nonce_shared_cancel_and_hash(lab_schema, make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        cid = companies["A"]
        admin = usuario(env, "outbox.lab.admin", cid, admin=True)
        normal = usuario(env, "outbox.lab.common", cid)
        e = como(env, admin)
        aid, cv, cv2 = seed(e)
        nonce = uuid4()
        with pytest.raises(M.AnexoErro):
            L.reservar(e, aid, cv, nonce, anexo=anexo())
        with pytest.raises(M.AnexoErro, match="primeiro contato"):
            L.reservar(e, aid, cv, nonce, texto="Olá")
        with pytest.raises(C.ChatErro):
            L.reservar(como(env, normal), aid, cv, nonce, texto="Olá", confirmar=True)
        e.apply_db_context()
        rid, state = L.reservar(e, aid, cv, nonce, texto="Olá", confirmar=True)
        assert state == "incerto" and L.reservar(e, aid, cv, nonce, texto="Olá") == (rid, state)
        with pytest.raises(M.AnexoErro, match="Nonce"):
            L.reservar(e, aid, cv, nonce, anexo=anexo(), confirmar=True)
        assert L.claim(e, aid, cv, rid) is None
        assert L.cancelar(e, aid, cv, rid, confirmar=True) == rid
        n2 = uuid4()
        rid2, _ = L.reservar(e, aid, cv, n2, anexo=anexo(), confirmar=True)
        assert L.reservar(e, aid, cv, n2, anexo=anexo(), confirmar=True) == (rid2, "incerto")
        for cvx, ax in ((cv2, anexo()), (cv, anexo(b"outro"))):
            with pytest.raises(M.AnexoErro, match="Nonce"):
                L.reservar(e, aid, cvx, n2, anexo=ax, confirmar=True)
        # Database integrity independently rejects a malformed digest.
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_outbox_lab.item SET sha256=%s WHERE id=%s", ("0" * 64, rid2))
        with pytest.raises(psycopg.errors.ForeignKeyViolation), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_outbox_lab.item SET destino=%s WHERE id=%s", ("123456789", rid2))
        assert env.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 2
        # Real RLS must hide the rows when allowed companies switch.
        b = Environment(env.conn, user_id=admin, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        env.conn.execute("SELECT set_config('mooduo.outbox_lab_empresa',%s,true)", (str(companies["B"]),))
        assert env.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 0
        # A stale/unrelated active-company variable is also insufficient.
        e.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 0
        L.escopo(e)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 2
        monkeypatch.delenv("MOODUO_TEST_EVOLUTION_OUTBOX_LAB")
        with pytest.raises(M.AnexoErro, match="desativado"):
            L.claim(e, aid, cv, rid2)


def test_pg_claim_ack_once_and_uncertainty(lab_schema, empresa_isolada):
    c = empresa_isolada
    with _admin() as admin:
        admin.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (c.user_id,))
    def fresh():
        return db.pooled_env(user_id=c.user_id, company_id=c.id, company_ids=[c.id])
    with fresh() as e:
        aid, cv, cv2 = seed(e)
    nonce = uuid4()
    barrier = Barrier(2)
    def reserve_once():
        barrier.wait(timeout=10)
        with fresh() as e:
            return L.reservar(e, aid, cv, nonce, anexo=anexo(), confirmar=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(reserve_once) for _ in range(2)]
        rs = [f.result(timeout=30) for f in futures]
    assert rs[0] == rs[1]
    rid = rs[0][0]
    barrier = Barrier(2)
    def claim_once():
        barrier.wait(timeout=10)
        with fresh() as e:
            return L.claim(e, aid, cv, rid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs = [pool.submit(claim_once) for _ in range(2)]
        outcomes = [f.result(timeout=30) for f in fs]
    assert sum(i is not None for i in outcomes) == 1
    token, binding, attachment = next(i for i in outcomes if i)
    assert binding.sha256 == attachment.sha256 and binding.nonce == nonce and binding.item == rid
    with fresh() as e:
        with pytest.raises(M.AnexoErro):
            L.cancelar(e, aid, cv, rid, confirmar=True)
        with pytest.raises(M.AnexoErro):
            L.finalizar(e, aid, cv, rid, uuid4(), ack())
        assert L.finalizar(e, aid, cv, rid, token, ack("123456789")) == "incerto"
    with fresh() as e:
        assert L.claim(e, aid, cv, rid) is None
        with pytest.raises(M.AnexoErro, match="incerta"):
            L.reservar(e, aid, cv, uuid4(), texto="Não reenviar")
        # A distinct conversation can be used; successful synthetic ACK proves only accepted.
        rid2, _ = L.reservar(e, aid, cv2, uuid4(), anexo=anexo(), confirmar=True)
    with fresh() as e:
        token2, _, _ = L.claim(e, aid, cv2, rid2)
    with fresh() as e:
        resposta = ack("5569999990002")
        resposta["key"]["id"] = "x" * 256
        assert L.finalizar(e, aid, cv2, rid2, token2, resposta) == "aceito"
        assert L.claim(e, aid, cv2, rid2) is None
        row = e.conn.execute("SELECT estado,id_externo FROM wa_evo_outbox_lab.item WHERE id=%s", (rid2,)).fetchone()
        assert row == ("aceito", "x" * 256)
        for invalido in ("", "x" * 257, "id/invalid"):
            with pytest.raises(psycopg.errors.CheckViolation), e.conn.transaction():
                e.conn.execute("UPDATE wa_evo_outbox_lab.item SET id_externo=%s WHERE id=%s", (invalido, rid2))


def test_pg_quota_concurrent_and_rollback(lab_schema, empresa_isolada, monkeypatch):
    c = empresa_isolada
    with _admin() as admin:
        admin.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (c.user_id,))
    def fresh():
        return db.pooled_env(user_id=c.user_id, company_id=c.id, company_ids=[c.id])
    with fresh() as e:
        aid, cv, cv2 = seed(e)
    with pytest.raises(RuntimeError), fresh() as e:
        L.reservar(e, aid, cv, uuid4(), anexo=anexo(), confirmar=True)
        raise RuntimeError("rollback fixture")
    with fresh() as e:
        L.escopo(e)
        assert e.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 0
    monkeypatch.setattr(L, "QUOTA", 7)
    barrier = Barrier(2)
    def run(target):
        barrier.wait(timeout=10)
        try:
            with fresh() as e:
                return L.reservar(e, aid, target, uuid4(), anexo=anexo(b"12345"), confirmar=True)
        except M.AnexoErro as err:
            return str(err)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs = [pool.submit(run, x) for x in (cv, cv2)]
        outcomes = [f.result(timeout=30) for f in fs]
    assert sum(isinstance(x, tuple) for x in outcomes) == 1
    assert sum(isinstance(x, str) and "Limite" in x for x in outcomes) == 1
    with fresh() as e:
        L.escopo(e)
        assert e.conn.execute("SELECT count(*) FROM wa_evo_outbox_lab.item").fetchone()[0] == 1
        # The synthetic storage is separate: no text placeholder or media record in the real ledger.
        assert e.conn.execute("SELECT count(*) FROM wa_evo_item WHERE company_id=%s", (c.id,)).fetchone()[0] == 0
