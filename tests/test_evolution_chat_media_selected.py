"""Synthetic PG and transport tests; no actual provider I/O or historical media."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat as chat
from mooduo.addons.mooduo_whatsapp import evolution_chat_media as media
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_queue_lab as queue
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_lab as lab
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_transport_lab as trans
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_recovery_worker as worker
from mooduo.addons.mooduo_whatsapp import evolution_chat_media_selected as selected
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as provider
from mooduo.orm import Environment
from tests.msg_helpers import como, usuario, voltar
from tests.qa_helpers import env_commit, empresa_isolada, web_qa  # noqa: F401
from tests.test_evolution_chat_local_state import account, conversation
from tests.test_evolution_chat_media import png
from tests.test_evolution_chat_media_queue_lab import INSTANCE, ORIGIN, _placeholder, _setup
from tests.test_evolution_chat_media_recovery_lab import ACCOUNT, NOW, OWNER, fixture
from tests.test_evolution_chat_media_recovery_transport_lab import Response


def enable(monkeypatch, cid):
    monkeypatch.setenv(queue.RUNTIME_FLAG, "1")
    monkeypatch.setenv(selected.FLAG, "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", INSTANCE)
    monkeypatch.setattr(chat, "_config", lambda _: (ORIGIN, "synthetic-key", INSTANCE))


def old_fixture(env, aid, cv, ident, stamp, *, with_proof=True):
    # Simulate a record originally received 20 min ago with independent proof.
    # This is synthetic fixture setup, never an old-record backfill in service code.
    env.conn.execute("UPDATE wa_evo_conta SET vinculado_em=clock_timestamp()-interval '1 hour' WHERE id=%s", (aid,))
    old = stamp - 1200
    item, evidence, result = _placeholder(env, aid, cv, ident, old)
    nonce = uuid4()
    if with_proof:
        selected._set_scope(env, env.company_id)
        env.conn.execute(
            """INSERT INTO wa_evo_media_selected(item_id,company_id,conta_id,conversa_id,nonce,
            sha256,tamanho,mime,vinculo_sha256,capturado_em,expira_em)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s)+interval '1 second',
                   to_timestamp(%s)+interval '48 hours')""",
            (item, env.company_id, aid, cv, nonce, evidence.sha256, evidence.length, evidence.mime,
             selected._binding(evidence), old, old))
    return item, nonce, evidence, result


def test_original_webhook_retain_no_replay_no_proof_no_backfill(make_env, monkeypatch):
    with make_env("A", allowed="A") as env:
        _, aid, _, identity, stamp = _setup(env, monkeypatch)
        cid = env.company_id
        enable(monkeypatch, cid)
        identity = replace(identity, owner_ref=provider.owner_ref(OWNER))
        env.conn.execute("""UPDATE wa_evo_conta SET owner_ref=%s,
             vinculado_em=clock_timestamp()-interval '1 hour' WHERE id=%s""", (identity.owner_ref, aid))
        monkeypatch.setattr(chat, "_identidade", lambda _: (identity, "synthetic-key"))
        secret = chat._secret(cid, aid)
        event, _, _ = fixture("imageMessage", png(), "image/png", False)
        event.update(instance=identity.instancia, sender=OWNER)
        event["data"]["messageTimestamp"] = stamp
        event["data"]["key"].update(id="new-proof", remoteJid="14155550123@s.whatsapp.net")
        assert not chat.receber(env, aid, "0"*64, event)
        assert chat.receber(env, aid, secret, event)
        assert chat.receber(env, aid, secret, event)
        selected._set_scope(env, cid)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_selected").fetchone()[0] == 1
        event["data"]["key"]["id"] = "old-with-hash"
        event["data"]["messageTimestamp"] = stamp - 1200
        assert chat.receber(env, aid, secret, event)
        event["data"]["key"]["id"] = "new-without-hash"
        event["data"]["messageTimestamp"] = stamp
        event["data"]["message"]["imageMessage"].pop("fileSha256")
        assert chat.receber(env, aid, secret, event)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_selected").fetchone()[0] == 1


def test_explicit_selected_scope_nonce_and_immutable_terminal(make_env, monkeypatch):
    with make_env("A", allowed="A") as env:
        uid, aid, cv, ident, stamp = _setup(env, monkeypatch)
        enable(monkeypatch, env.company_id)
        item, nonce, e, result = old_fixture(env, aid, cv, ident, stamp)
        old, missing_nonce, _, _ = old_fixture(env, aid, cv, ident, stamp, with_proof=False)
        common = usuario(env, "selected.common", env.company_id)
        common_env = como(env, common)
        selected._set_scope(common_env, env.company_id)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media_selected").fetchone()[0] == 0
        with pytest.raises(chat.ChatErro):
            selected.solicitar(common_env, cv, item, nonce, confirmar=True)
        op = como(env, uid)
        msgs = [{"id":str(x),"midia":{"estado":"indisponivel","tipo":"imagem"}} for x in (item,old)]
        selected.estados(op, cv, msgs)
        assert msgs[0]["midia"]["recuperacao"] == {"estado":"elegivel","nonce":str(nonce)}
        assert msgs[1]["midia"]["recuperacao"] == {"estado":"sem_prova"}
        for args in [(cv,item,uuid4(),True),(uuid4(),item,nonce,True),(cv,item,nonce,False),(cv,old,missing_nonce,True)]:
            with pytest.raises(chat.ChatErro):
                selected.solicitar(op,*args[:3],confirmar=args[3])
        assert selected.solicitar(op,cv,item,nonce,confirmar=True) == "pendente"
        with pytest.raises(chat.ChatErro):
            selected.solicitar(op,cv,item,nonce,confirmar=True)
        voltar(env)
        ticket = selected.reservar_proximo(env,ident)
        assert ticket and ticket.item_id==item and ticket.evidence==e
        assert selected.auto_guard(env,(env.company_id,aid))[0]
        assert selected.reservar_proximo(env,ident) is None
        assert not selected.concluir(env,replace(ticket,token=uuid4()),result)
        assert selected.vinculo_valido(env,ticket)
        assert selected.concluir(env,ticket,result)
        assert not selected.concluir(env,ticket,result)
        row = env.conn.execute("""SELECT estado,sha256,vinculo_sha256,solicitado_por,nonce
                    FROM wa_evo_media_selected WHERE item_id=%s""",(item,)).fetchone()
        assert row==("recuperado",None,None,uid,nonce)
        assert env.conn.execute("SELECT dados FROM wa_evo_media WHERE item_id=%s",(item,)).fetchone()[0]==result.dados
        assert env.conn.execute("SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='wa_evo_media_selected'::regclass").fetchone()==(True,True)


def test_selected_wrong_integrity_and_revoked_operator_fail_closed(make_env, monkeypatch):
    with make_env("A", allowed="A") as env:
        uid, aid, cv, ident, stamp = _setup(env, monkeypatch)
        enable(monkeypatch, env.company_id)
        item, nonce, _, result = old_fixture(env, aid, cv, ident, stamp)
        op = como(env, uid)
        selected.solicitar(op,cv,item,nonce,confirmar=True)
        voltar(env)
        ticket = selected.reservar_proximo(env,ident)
        assert ticket
        assert not selected.concluir(env,ticket,media.Midia("imagem","Imagem","disponivel","image/png",png(9)))
        assert env.conn.execute("SELECT estado,sha256 FROM wa_evo_media_selected WHERE item_id=%s",(item,)).fetchone()==("recusado",None)
        # Revoke a previously selected operator before any provider read.
        second, second_nonce, _, _ = old_fixture(env,aid,cv,ident,stamp)
        op = como(env,uid)
        selected.solicitar(op,cv,second,second_nonce,confirmar=True)
        voltar(env)
        env.conn.execute("UPDATE core_user SET is_admin=false WHERE id=%s",(uid,))
        assert not selected._admin_atual(env,uid)
        assert not selected.concluir(env,ticket,result)
        assert env.conn.execute("SELECT estado,dados FROM wa_evo_media WHERE item_id=%s",(second,)).fetchone()==("indisponivel",None)


def test_selected_pending_operator_revoked_before_claim(make_env, monkeypatch):
    with make_env("A", allowed="A") as env:
        uid, aid, cv, ident, stamp = _setup(env, monkeypatch)
        enable(monkeypatch, env.company_id)
        item, nonce, _, _ = old_fixture(env, aid, cv, ident, stamp)
        selected.solicitar(como(env, uid), cv, item, nonce, confirmar=True)
        voltar(env)
        env.conn.execute("UPDATE core_user SET is_admin=false WHERE id=%s", (uid,))
        assert selected.reservar_proximo(env, ident) is None
        assert env.conn.execute("SELECT estado,sha256 FROM wa_evo_media_selected WHERE item_id=%s",
                                (item,)).fetchone() == ("recusado", None)


def test_selected_disabled_retention_purges_proofs_and_closes_pending(make_env, monkeypatch):
    with make_env("A", allowed="A") as env:
        uid, aid, cv, ident, stamp = _setup(env, monkeypatch)
        enable(monkeypatch, env.company_id)
        item, nonce, _, _ = old_fixture(env, aid, cv, ident, stamp)
        unused, _, _, _ = old_fixture(env, aid, cv, ident, stamp)
        selected.solicitar(como(env, uid), cv, item, nonce, confirmar=True)
        voltar(env)
        monkeypatch.delenv(selected.FLAG)
        selected.limpar(env, ident)
        assert env.conn.execute("SELECT estado,sha256 FROM wa_evo_media_selected WHERE item_id=%s",
                                (item,)).fetchone() == ("recusado", None)
        assert env.conn.execute("SELECT 1 FROM wa_evo_media_selected WHERE item_id=%s", (unused,)).fetchone() is None
        assert selected.reservar_proximo(env, ident) is None


def test_selected_transport_requires_original_proof_not_provider_self_assertion():
    event, source, response = fixture("imageMessage", png(), "image/png", False)
    evidence = lab.evidence_from_authenticated_event(ACCOUNT,event,now=NOW)
    assert evidence
    calls=[]
    def open_mock(req,timeout):
        calls.append(req.full_url)
        return Response(source if len(calls)==1 else response)
    def recover(proof, now):
        return trans.recover_selected_event(proof,"synthetic",now=now,abrir=open_mock,
                                             authenticate=lambda:ACCOUNT,same_binding=lambda:True)
    assert recover(replace(evidence,sha256=b"x"*32),NOW+1200) is None and len(calls)==1
    calls.clear()
    assert recover(evidence,NOW+48*60*60+1) is None and not calls
    assert recover(evidence,NOW+1200).dados==png() and len(calls)==2
    calls.clear()
    assert trans.recover_event_lab(evidence,"synthetic",now=NOW+1200,abrir=open_mock,
                                  authenticate=lambda:ACCOUNT,same_binding=lambda:True) is None and not calls


def test_selected_worker_committed_before_external_io(make_env, companies, monkeypatch):
    cid=companies["A"]
    with make_env("A",allowed="A",rollback=False) as env:
        uid,aid,cv,ident,stamp=_setup(env,monkeypatch)
        enable(monkeypatch,cid)
        item,nonce,evidence,expected=old_fixture(env,aid,cv,ident,stamp)
        selected.solicitar(como(env,uid),cv,item,nonce,confirmar=True)
        voltar(env)

    @contextmanager
    def fresh():
        with db.connect() as conn,conn.transaction():
            e=Environment(conn,user_id=None,company_id=cid,company_ids=[cid])
            e.apply_db_context()
            conn.execute("SET LOCAL lock_timeout='2s'")
            yield e

    _,source,result=fixture("imageMessage",expected.dados,"image/png",False)
    source_row=source["messages"]["records"][0]
    source_row.update(instanceId=ident.provider_id,messageTimestamp=evidence.timestamp)
    source_row["key"].update(id=evidence.message_id,remoteJid=evidence.number+"@s.whatsapp.net")
    calls=[]
    def verify(*_a,**_kw):
        with fresh() as env:
            assert selected._worker_scope(env,ident)==(cid,aid)
            assert env.conn.execute("SELECT estado,token IS NOT NULL FROM wa_evo_media_selected WHERE item_id=%s",(item,)).fetchone()==("reservado",True)
        calls.append("identity")
        return ident
    def open_mock(req,**_kw):
        if "/findMessages/" in req.full_url:
            calls.append("source")
            return Response(source)
        assert "/getBase64FromMediaMessage/" in req.full_url
        calls.append("media")
        return Response(result)

    try:
        monkeypatch.setattr(worker.provider,"verificar",verify)
        assert worker.tick(cid,Event(),env_factory=fresh,abrir=open_mock,now=lambda:stamp)
        assert calls==["identity","source","identity","media","identity"]
        assert not worker.tick(cid,Event(),env_factory=fresh,abrir=open_mock,now=lambda:stamp)
        assert len(calls)==5
        with fresh() as env:
            selected._worker_scope(env,ident)
            assert env.conn.execute("SELECT estado,sha256 FROM wa_evo_media_selected WHERE item_id=%s",(item,)).fetchone()==("recuperado",None)
    finally:
        with make_env("A",allowed="A",rollback=False) as env:
            env.conn.execute("DELETE FROM wa_evo_item WHERE company_id=%s AND conta_id=%s",(cid,aid))
            env.conn.execute("DELETE FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s",(cid,aid))
            env.conn.execute("DELETE FROM wa_evo_conta WHERE company_id=%s AND id=%s",(cid,aid))
            env.conn.execute("DELETE FROM core_user WHERE id=%s",(uid,))


def test_selected_http_ssr_poll_csrf_and_one_explicit_request(web_qa, monkeypatch):
    cid,uid=web_qa.empresa.id,web_qa.empresa.user_id
    enable(monkeypatch,cid)
    with env_commit(cid) as env:
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(uid,))
        aid=account(env,cid,uid)
        cv=conversation(env,cid,aid)
        ident=provider.Identidade(ORIGIN,INSTANCE,"synthetic","a"*64,aid.hex*2)
        stamp=env.conn.execute("SELECT floor(extract(epoch FROM clock_timestamp()))::bigint").fetchone()[0]
        item,nonce,_,_=old_fixture(env,aid,cv,ident,stamp)
        old,_,_,_=old_fixture(env,aid,cv,ident,stamp,with_proof=False)
    link=f"/chat/evolution/{cv}"
    html=web_qa.get(link)
    assert html.status_code==200 and f'data-evo-recover="{item}"' in html.text
    assert f'data-evo-recover="{old}"' not in html.text
    assert "Não temos prova confiável da origem deste arquivo." in html.text
    assert 'id="evo-recover-submit" disabled' in html.text
    def poll():
        return {m["id"]:m["midia"]["recuperacao"] for m in web_qa.get(f"/chat/evolution/estado?conversa={cv}").json()["conversa"]["mensagens"]}
    assert poll()[str(item)]=={"estado":"elegivel","nonce":str(nonce)}
    assert poll()[str(old)]=={"estado":"sem_prova"}
    endpoint=link+f"/midia/{item}/recuperar"
    payload={"nonce":str(nonce),"confirmar":True}
    web_qa.sem_csrf_auto=True
    try:
        assert web_qa.post(endpoint,json=payload).status_code==403
    finally:
        web_qa.sem_csrf_auto=False
    assert web_qa.post(endpoint,json={**payload,"confirmar":False}).status_code==422
    assert web_qa.post(endpoint,json={**payload,"nonce":str(uuid4())}).status_code==409
    assert web_qa.post(link+f"/midia/{old}/recuperar",json=payload).status_code==409
    assert web_qa.post(endpoint,json=payload).status_code==202
    assert web_qa.post(endpoint,json=payload).status_code==409
    assert poll()[str(item)]=={"estado":"verificando"}
    assert poll()[str(old)]=={"estado":"sem_prova"}
