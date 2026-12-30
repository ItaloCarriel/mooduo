"""Real route/ledger path, ONLY synthetic PostgreSQL and fake provider transport."""
import base64
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

import psycopg
import pytest

from mooduo import db
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media as OUT
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.qa_helpers import _admin, env_commit, empresa_isolada, web_qa  # noqa: F401
from tests.test_evolution_chat_cancelamento import config, set_config
from tests.test_evolution_chat_media import SILENCE, data, png
from tests.test_evolution_chat_transport import DEST, ORIGIN, OWNER, ROW, Response


@pytest.fixture()
def scope(empresa_isolada, monkeypatch):
    c=empresa_isolada
    identity=config(monkeypatch,c.id)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA",raising=False)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA","1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_RECEIPTS","1")
    with _admin() as admin:
        admin.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(c.user_id,))
    depth=[0]
    @contextmanager
    def fresh():
        depth[0]+=1
        try:
            with db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id]) as e:
                yield e
        finally:
            depth[0]-=1
    with fresh() as e:
        set_config(e)
        aid=C.vincular(e,confirmar=True)
        cv=C.iniciar_numero(e,DEST)
    def verify(*_a,**_k):
        assert depth==[0]
        return identity
    monkeypatch.setattr(T,"verificar",verify)
    return c,identity,fresh,aid,cv,depth


def autorizar(e, aid, identity):
    e.conn.execute("SELECT set_config('mooduo.evo_saida_empresa',%s,true)",(str(e.company_id),))
    e.conn.execute("INSERT INTO wa_evo_midia_autorizacao VALUES(%s,%s,%s,true,now())",
                   (e.company_id,aid,identity.conta_ref))


def ack(kind, mid, number=DEST):
    return {"key":{"id":mid,"fromMe":True,"remoteJid":number+"@s.whatsapp.net"},
            "messageType":kind,"message":{kind:{}}}


def test_gate_commit_ack_echo_and_read(scope,monkeypatch):
    c,identity,fresh,aid,cv,depth=scope
    nonce=uuid4()
    kwargs=dict(conversa=cv,nonce=nonce,dados=png(),mime="image/png",nome="foto.png",origem="camera",
                confirmar=True,consentimento=True)
    calls=[]
    def abrir(req,timeout):
        assert depth==[0] and req.method=="POST"
        assert req.full_url==ORIGIN+"/message/sendMedia/pilot" and timeout==12
        payload=json.loads(req.data)
        assert payload["number"]==DEST and payload["mediatype"]=="image" and payload["mimetype"]=="image/jpeg"
        assert base64.b64decode(payload["media"]).startswith(b"\xff\xd8\xff")
        with fresh() as e:
            row=e.conn.execute("""SELECT id,midia_token,midia_ack_id,disparada_em,dispatch_token,midia_fonte
                FROM wa_evo_item WHERE chave=%s""",(str(nonce),)).fetchone()
            assert row[1] and row[2:]==(None,None,None,"provider")
        calls.append(row[0])
        return Response(ack("imageMessage","real-image"))
    with pytest.raises(M.AnexoErro,match="habilitado"):
        OUT._enviar(fresh,**kwargs,abrir=abrir)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA","1")
    with pytest.raises(M.AnexoErro,match="não autorizado"):
        OUT._enviar(fresh,**kwargs,abrir=abrir)
    with fresh() as e:
        autorizar(e,aid,identity)
    with pytest.raises(M.AnexoErro,match="autorização"):
        OUT._enviar(fresh,**{**kwargs,"consentimento":False},abrir=abrir)
    assert OUT._enviar(fresh,**kwargs,abrir=abrir)=="aceito"
    assert OUT._enviar(fresh,**kwargs,abrir=abrir)=="aceito" and len(calls)==1
    with pytest.raises(M.AnexoErro,match="Nonce"):
        OUT._enviar(fresh,**{**kwargs,"dados":png(188)},abrir=abrir)
    rid=calls[0]
    with fresh() as e:
        f=C.ficha(e,cv)
        assert not f["bloqueado"] and f["anexos_habilitados"]
        assert f["mensagens"][0]["estado"]=="aceito" and f["mensagens"][0]["recibo"]==""
        assert C.arquivo_midia(e,cv,rid)[0]=="image/jpeg"
        assert C.resumo(e)["conversas"][0]["previa_estado"]=="aceito"
        with pytest.raises(psycopg.errors.CheckViolation),e.conn.transaction():
            e.conn.execute("UPDATE wa_evo_item SET disparada_em=now(),dispatch_token=%s WHERE id=%s",(uuid4(),rid))
        with pytest.raises(M.AnexoErro):
            OUT.arquivo(e,uuid4(),rid)
        assert not C._claim(e,cv,rid)
    # Already authenticated synthetic echo, then authenticated actual-status shape.
    monkeypatch.setattr(T,"verificar",lambda *_a,**_k: identity)
    with db.pooled_env(user_id=None,company_id=c.id,company_ids=[c.id]) as e:
        payload={"event":"messages.upsert","instance":"pilot","sender":OWNER,
                 "data":{**data(raw=png()),"key":{"id":"real-image","remoteJid":DEST+"@s.whatsapp.net","fromMe":True},
                         "messageTimestamp":int(datetime.now(timezone.utc).timestamp())}}
        assert C.receber(e,aid,C._secret(c.id,aid),payload)
        assert not C.receber(e,aid,C._secret(c.id,aid),{"event":"messages.update","instance":"pilot","sender":OWNER,
                 "data":{"keyId":"real-image","remoteJid":DEST+"@s.whatsapp.net","fromMe":True,
                         "instanceId":ROW["id"],"status":"SERVER_ACK"}})
        assert C.receber(e,aid,C._secret(c.id,aid),{"event":"messages.update","instance":"pilot","sender":OWNER,
                 "data":{"keyId":"real-image","remoteJid":DEST+"@s.whatsapp.net","fromMe":True,
                         "instanceId":ROW["id"],"status":"READ"}})
    with fresh() as e:
        assert len(C.ler(e,cv))==1 and C.ficha(e,cv)["mensagens"][0]["recibo"]=="lida"
        assert e.conn.execute("SELECT count(*) FROM wa_evo_item WHERE conversa_id=%s",(cv,)).fetchone()[0]==2
        assert C.reservar(e,cv,uuid4(),"texto depois da imagem",consentimento=False)[0]


def test_audio_unknown_is_never_retried_and_abandon_is_audited(scope,monkeypatch):
    _c,identity,fresh,aid,cv,depth=scope
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA","1")
    with fresh() as e:
        autorizar(e,aid,identity)
    calls=[]
    def abrir(req,timeout):
        assert depth==[0] and timeout==12 and req.full_url==ORIGIN+"/message/sendWhatsAppAudio/pilot"
        payload=json.loads(req.data)
        assert payload["encoding"] is False and base64.b64decode(payload["audio"])==SILENCE
        calls.append(req)
        raise TimeoutError()
    nonce=uuid4()
    kwargs=dict(conversa=cv,nonce=nonce,dados=SILENCE,mime="audio/ogg",nome="gravacao.ogg",origem="microfone",
                confirmar=True,consentimento=True)
    assert OUT._enviar(fresh,**kwargs,abrir=abrir)=="incerto"
    assert OUT._enviar(fresh,**kwargs,abrir=abrir)=="incerto" and len(calls)==1
    with fresh() as e:
        f=C.ficha(e,cv)
        assert not f["bloqueado"] and f["mensagens"][0]["recibo"]==""
        assert f["mensagens"][0]["cancelamento"]=="encerrado_sem_confirmacao"
        rid=UUID(f["mensagens"][0]["id"])
        # Same audio under a fresh nonce is still protected; independent text is not blocked.
        with pytest.raises(M.AnexoErro, match="mesmo arquivo"):
            OUT.reservar(e,cv,uuid4(),SILENCE,"audio/ogg","novo-nome.ogg","microfone",identity,
                         confirmar=True,consentimento=False)
        fresh_text, _ = C.reservar(e,cv,uuid4(),"texto distinto",consentimento=False)
        assert fresh_text != rid
        fresh_file, _ = OUT.reservar(e,cv,uuid4(),b"arquivo independente","text/plain","novo.txt","arquivo",identity,
                                      confirmar=True,consentimento=False)
        assert fresh_file not in (rid, fresh_text)
        with pytest.raises(C.ChatErro):
            C.cancelar_tentativa(e,cv,rid,rid,modo="antes_disparo",confirmar=True)
        assert C.cancelar_tentativa(e,cv,rid,rid,modo="encerrado_sem_confirmacao",confirmar=True)
        assert not C.ficha(e,cv)["bloqueado"]
        assert e.conn.execute("SELECT count(*) FROM wa_evo_midia_resolucao WHERE item_id=%s",(rid,)).fetchone()[0]==1
        assert e.conn.execute("SELECT midia_ack_id FROM wa_evo_item WHERE id=%s",(rid,)).fetchone()[0] is None


def test_http_upload_csrf_size_confirmation_and_protected_read(web_qa,monkeypatch):
    c=web_qa.empresa
    identity=config(monkeypatch,c.id)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA","1")
    with env_commit(c.id) as e:
        segmentos._gravar(e.conn,c.id,"mooduo_whatsapp",True,"manual")
        segmentos.limpar_cache()
        set_config(e)
        e.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(c.user_id,))
    with db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id]) as e:
        aid=C.vincular(e,confirmar=True)
        cv=C.iniciar_numero(e,DEST)
        autorizar(e,aid,identity)
    sends=[]
    def abrir(req,timeout):
        sends.append(req)
        return Response(ack("documentMessage","real-document"))
    original=OUT._transportar
    monkeypatch.setattr(OUT,"_transportar",lambda claim,key,**_k: original(claim,key,abrir=abrir))
    link=f"/chat/evolution/{cv}"
    assert web_qa.get(link).status_code==200
    form={"chave":str(uuid4()),"origem":"arquivo","confirmar":"1","consentimento":"1"}
    files={"arquivo":("Meu arquivo.txt",b"synthetic document","text/plain")}
    web_qa.sem_csrf_auto=True
    try:
        assert web_qa.post(link+"/anexos",data=form,files=files).status_code==403 and not sends
    finally:
        web_qa.sem_csrf_auto=False
    assert web_qa.post(link+"/anexos",data={**form,"confirmar":"0"},files=files).status_code==400
    assert web_qa.post(link+"/anexos",data=form,files={"arquivo":("bad.txt",b"x"*(M.MAX_BYTES+20000),"text/plain")}).status_code==413
    assert web_qa.post(link+"/anexos",data=form,files={"arquivo":("bad.svg",b"<svg/>","image/svg+xml")}).status_code==409
    assert not sends
    r=web_qa.post(link+"/anexos",data=form,files=files)
    assert r.status_code==200 and r.json()=={"estado":"aceito"} and len(sends)==1
    with db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id]) as e:
        url=C.ficha(e,cv)["mensagens"][0]["midia"]["url"]
    r=web_qa.get(url)
    assert r.status_code==200 and r.content==b"synthetic document"
    assert r.headers["content-disposition"].startswith("attachment;") and r.headers["x-content-type-options"]=="nosniff"
    assert web_qa.get(f"/chat/evolution/{uuid4()}/midia/{url.rsplit('/',1)[-1]}").status_code==404
