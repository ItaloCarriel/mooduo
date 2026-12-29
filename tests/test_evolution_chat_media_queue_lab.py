"""Real PostgreSQL synthetic queue, no provider, no actual media or external effects."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege

from mooduo.addons.mooduo_whatsapp import evolution_chat_media as media
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_queue_lab as queue
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_lab as lab
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as transport
from tests.msg_helpers import como, usuario, voltar
from tests.test_evolution_chat_local_state import account, conversation, message
from tests.test_evolution_chat_media import png

ORIGIN = "https://synthetic.invalid"
INSTANCE = "lab-unread"


def _setup(env, monkeypatch):
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", INSTANCE)
    monkeypatch.setattr(queue.chat, "_config", lambda env: None)
    cid = env.company_id
    uid = usuario(env, "evo.media.queue.lab", cid, admin=True)
    aid = account(env, cid, uid)
    env.conn.execute("UPDATE wa_evo_conta SET vinculado_em=clock_timestamp()-interval '1 minute' WHERE id=%s", (aid,))
    cv = conversation(env, cid, aid)
    ident = transport.Identidade(ORIGIN, INSTANCE, "synthetic", "a"*64, aid.hex*2)
    stamp = env.conn.execute("SELECT floor(extract(epoch FROM clock_timestamp()))::bigint").fetchone()[0]
    return uid, aid, cv, ident, stamp


def _placeholder(env, aid, cv, ident, stamp, direction="entrada", state="indisponivel", color=0):
    cid = env.company_id
    item = message(env, cid, aid, cv, direction, datetime.fromtimestamp(stamp, timezone.utc))
    raw = png(color)
    env.conn.execute("""INSERT INTO wa_evo_media(item_id,company_id,conta_id,conversa_id,tipo,estado)
                        VALUES(%s,%s,%s,%s,'imagem',%s)""", (item,cid,aid,cv,state))
    evidence = lab.Evidence(ident,item.hex,"14155550123",direction=="saida_externa",stamp,
                            "imageMessage","image/png",len(raw),hashlib.sha256(raw).digest())
    return item,evidence,media.Midia("imagem","Imagem","disponivel","image/png",raw)


def test_exact_queue_and_fenced_finish(make_env,monkeypatch):
    with make_env("A",allowed="A") as env:
        uid,aid,cv,ident,stamp=_setup(env,monkeypatch)
        item,e,result=_placeholder(env,aid,cv,ident,stamp)
        assert queue.reservar_evento(env,cv,item,replace(e,number="14155550124")) is False
        assert queue.reservar_evento(env,cv,item,e) is True
        assert queue.reservar_evento(env,cv,item,e) is False
        assert queue.reservar_proximo(env,replace(ident,conta_ref="b"*64)) is None
        ticket=queue.reservar_proximo(env,ident)
        assert ticket and ticket.item_id==item and ticket.evidence==e
        assert queue.reservar_proximo(env,ident) is None
        assert queue.vinculo_valido(env,ticket)
        assert not queue.concluir(env,replace(ticket,token=uuid4()),result)
        assert not queue.concluir(env,replace(ticket,company_id=uuid4()),result)
        assert queue.concluir(env,ticket,result)
        assert not queue.concluir(env,ticket,result)
        assert not queue.reservar_evento(env,cv,item,e)
        assert env.conn.execute("SELECT estado,dados FROM wa_evo_media WHERE item_id=%s",(item,)).fetchone()==("disponivel",result.dados)
        assert env.conn.execute("""SELECT estado,token,sha256,tamanho,mime FROM wa_evo_media_recovery_job
                                  WHERE item_id=%s""",(item,)).fetchone()==("encerrado",None,None,None,None)
        # No operator can read the worker-only job even within the allowed company.
        op=como(env,uid)
        assert op.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job").fetchone()[0]==0
        assert queue.reservar_proximo(op,ident) is None
        voltar(env)
        assert env.conn.execute("SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='wa_evo_media_recovery_job'::regclass").fetchone()==(True,True)


def test_wrong_bytes_closes_without_retry_and_rate_cap(make_env,monkeypatch):
    with make_env("A",allowed="A") as env:
        _,aid,cv,ident,stamp=_setup(env,monkeypatch)
        jobs=[_placeholder(env,aid,cv,ident,stamp,color=i) for i in range(3)]
        for item,e,_ in jobs:
            assert queue.reservar_evento(env,cv,item,e)
        first=queue.reservar_proximo(env,ident)
        assert first and first.item_id==jobs[0][0]
        wrong=media.Midia("imagem","Imagem","disponivel","image/png",png(99))
        assert not queue.concluir(env,first,wrong)
        assert env.conn.execute("SELECT estado,dados FROM wa_evo_media WHERE item_id=%s",(first.item_id,)).fetchone()==("indisponivel",None)
        assert not queue.reservar_evento(env,cv,first.item_id,first.evidence)
        second=queue.reservar_proximo(env,ident)
        assert second and second.item_id==jobs[1][0]
        assert not queue.concluir(env,second,None)
        assert queue.reservar_proximo(env,ident) is None
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job WHERE estado='encerrado'").fetchone()[0]==2


def test_expired_lease_and_stale_event_never_reclaim(make_env,monkeypatch):
    with make_env("A",allowed="A") as env:
        _,aid,cv,ident,stamp=_setup(env,monkeypatch)
        old,e,_=_placeholder(env,aid,cv,ident,stamp-901)
        assert not queue.reservar_evento(env,cv,old,e)
        item,e,result=_placeholder(env,aid,cv,ident,stamp)
        assert queue.reservar_evento(env,cv,item,e)
        ticket=queue.reservar_proximo(env,ident)
        assert ticket
        env.conn.execute("""UPDATE wa_evo_media_recovery_job SET reservado_em=clock_timestamp()-interval '2 minutes',
                    lease_ate=clock_timestamp()-interval '1 minute' WHERE item_id=%s""",(item,))
        assert not queue.vinculo_valido(env,ticket)
        assert not queue.concluir(env,ticket,result)
        assert queue.reservar_proximo(env,ident) is None
        assert queue.limpar_expirados(env,ident)==0
        assert env.conn.execute("SELECT estado,dados FROM wa_evo_media WHERE item_id=%s",(item,)).fetchone()==("indisponivel",None)


def test_company_and_flag_guard(make_env,companies,monkeypatch):
    with make_env("A",allowed="A") as env:
        _,aid,cv,ident,stamp=_setup(env,monkeypatch)
        item,e,_=_placeholder(env,aid,cv,ident,stamp)
        monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB")
        assert not queue.reservar_evento(env,cv,item,e)
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB","1")
        assert queue.reservar_evento(env,cv,item,e)
        with pytest.raises(InsufficientPrivilege),env.conn.transaction():
            env.conn.execute("""INSERT INTO wa_evo_media_recovery_job(item_id,company_id,conta_id,conversa_id,
                         sha256,tamanho,mime,expira_em) VALUES(%s,%s,%s,%s,%s,%s,%s,clock_timestamp()+interval '1 minute')""",
                             (uuid4(),companies["B"],aid,cv,e.sha256,e.length,e.mime))
        env.conn.execute("SELECT set_config('mooduo.evo_recuperacao_empresa',%s,true)",(str(companies["B"]),))
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job").fetchone()[0]==0


def test_runtime_webhook_enqueues_only_new_authenticated_placeholder(make_env, monkeypatch):
    from mooduo.addons.mooduo_whatsapp import evolution_chat as chat
    from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_worker as worker
    from tests.test_evolution_chat_media_recovery_lab import OWNER, fixture

    with make_env("A", allowed="A") as env:
        _, aid, _, ident, stamp = _setup(env, monkeypatch)
        cid = env.company_id
        ident = replace(ident, owner_ref=transport.owner_ref(OWNER))
        env.conn.execute("UPDATE wa_evo_conta SET owner_ref=%s WHERE id=%s", (ident.owner_ref, aid))
        monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB")
        monkeypatch.setenv(queue.RUNTIME_FLAG, "1")
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
        monkeypatch.setattr(chat, "_identidade", lambda _: (ident, "synthetic-key"))
        monkeypatch.setattr(worker.time, "time", lambda: stamp)
        secret = chat._secret(cid, aid)
        evt, _, _ = fixture()
        evt.update(instance=ident.instancia, sender=OWNER)
        evt["data"]["messageTimestamp"] = stamp
        evt["data"]["key"]["remoteJid"] = "14155550123@s.whatsapp.net"
        evt["data"]["key"]["id"] = "new-media"
        assert not chat.receber(env, aid, "0"*64, evt)
        assert chat.receber(env, aid, secret, evt)
        assert chat.receber(env, aid, secret, evt)
        item = env.conn.execute("SELECT id FROM wa_evo_item WHERE id_externo='new-media'").fetchone()[0]
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job WHERE item_id=%s", (item,)).fetchone()[0] == 1
        ticket = queue.reservar_proximo(env, ident)
        assert ticket and ticket.item_id == item
        assert datetime.fromtimestamp(ticket.evidence.timestamp, timezone.utc).timestamp() == stamp
        assert ticket.evidence.message_id == "new-media"
        evt["data"]["key"]["id"] = "no-proof"
        evt["data"]["message"]["imageMessage"].pop("fileSha256")
        assert chat.receber(env, aid, secret, evt)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job").fetchone()[0] == 1
        monkeypatch.delenv(queue.RUNTIME_FLAG)
        evt["data"]["key"]["id"] = "runtime-disabled"
        assert chat.receber(env, aid, secret, evt)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_recovery_job").fetchone()[0] == 1


def test_worker_real_postgres_commits_lease_before_provider_read(make_env, companies, monkeypatch):
    from contextlib import contextmanager
    from threading import Event
    from mooduo import db
    from mooduo.orm import Environment
    from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_worker as worker
    from tests.test_evolution_chat_media_recovery_lab import fixture
    from tests.test_evolution_chat_media_recovery_transport_lab import Response

    cid = companies["A"]
    with make_env("A", allowed="A", rollback=False) as env:
        uid, aid, cv, ident, stamp = _setup(env, monkeypatch)
        monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB")
        monkeypatch.setenv(queue.RUNTIME_FLAG, "1")
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
        monkeypatch.setattr(queue.chat, "_config", lambda _: (ORIGIN, "synthetic-key", INSTANCE))
        item, evidence, expected = _placeholder(env, aid, cv, ident, stamp)
        assert queue.reservar_evento(env, cv, item, evidence)

    @contextmanager
    def fresh():
        with db.connect() as conn, conn.transaction():
            e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid])
            e.apply_db_context()
            conn.execute("SET LOCAL lock_timeout='2s'")
            yield e

    _event, source, result = fixture("imageMessage", expected.dados, "image/png", False)
    row = source["messages"]["records"][0]
    row.update(instanceId=ident.provider_id, messageTimestamp=stamp)
    row["key"].update(id=evidence.message_id, remoteJid=evidence.number+"@s.whatsapp.net")
    calls = []

    def verify(*_args, **_kwargs):
        # This independent transaction must acquire the same account lock and
        # see an already committed reservation, before any provider media read.
        with fresh() as env:
            assert queue._scope(env, ident) == (cid, aid)
            reservation = env.conn.execute(
                "SELECT estado,token FROM wa_evo_media_recovery_job WHERE item_id=%s", (item,)).fetchone()
            assert reservation and reservation[0] == "reservado" and reservation[1] is not None
        calls.append("identity")
        return ident

    def open_mock(req, **_kwargs):
        if "/findMessages/" in req.full_url:
            calls.append("source")
            return Response(source)
        assert "/getBase64FromMediaMessage/" in req.full_url
        calls.append("media")
        return Response(result)

    try:
        monkeypatch.setattr(worker.provider, "verificar", verify)
        assert worker.tick(cid, Event(), env_factory=fresh, abrir=open_mock, now=lambda: stamp)
        assert calls == ["identity", "source", "identity", "media", "identity"]
        with fresh() as env:
            assert queue._scope(env, ident) == (cid, aid)
            assert env.conn.execute("SELECT estado,dados FROM wa_evo_media WHERE item_id=%s", (item,)).fetchone() == (
                "disponivel", expected.dados)
            assert env.conn.execute("SELECT estado,sha256 FROM wa_evo_media_recovery_job WHERE item_id=%s", (item,)).fetchone() == (
                "encerrado", None)
        assert not worker.tick(cid, Event(), env_factory=fresh, abrir=open_mock, now=lambda: stamp)
        assert calls == ["identity", "source", "identity", "media", "identity"]
    finally:
        with make_env("A", allowed="A", rollback=False) as env:
            env.conn.execute("DELETE FROM wa_evo_item WHERE company_id=%s AND conta_id=%s",(cid,aid))
            env.conn.execute("DELETE FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s",(cid,aid))
            env.conn.execute("DELETE FROM wa_evo_conta WHERE company_id=%s AND id=%s",(cid,aid))
            env.conn.execute("DELETE FROM core_user WHERE id=%s",(uid,))
