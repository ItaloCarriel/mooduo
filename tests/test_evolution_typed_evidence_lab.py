"""Synthetic PostgreSQL echo/receipt evidence. No provider operation or real status."""
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests import evolution_real_attachment_lab as B
from tests import evolution_typed_claim_lab as Q
from tests import evolution_typed_evidence_lab as E
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401
from tests.test_evolution_chat_cancelamento import config, set_config
from tests.test_evolution_chat_media import data, png
from tests.test_evolution_chat_transport import DEST, ROW
from tests.test_evolution_real_attachment_lab import reserve


@pytest.fixture()
def scope(empresa_isolada,monkeypatch):
    c=empresa_isolada
    identity=config(monkeypatch,c.id)
    for key in ("MOODUO_TEST_EVOLUTION_REAL_LEDGER","MOODUO_TEST_EVOLUTION_TYPED_CLAIM",
                "MOODUO_TEST_EVOLUTION_TYPED_EVIDENCE","MOODUO_WA_EVOLUTION_CHAT_MEDIA",
                "MOODUO_WA_EVOLUTION_CHAT_RECEIPTS"):
        monkeypatch.setenv(key,"1")
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY",raising=False)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA_RECOVERY_LAB",raising=False)
    with _admin() as a:
        a.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(c.user_id,))
    def fresh():
        return db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id])
    def incoming():
        return db.pooled_env(user_id=None,company_id=c.id,company_ids=[c.id])
    with fresh() as e:
        set_config(e)
        aid=C.vincular(e,confirmar=True)
        cv=C.iniciar_numero(e,DEST)
        cv2=C.iniciar_numero(e,"+14155550101")
        secret=C.segredo_webhook(e)
    return c,identity,fresh,incoming,aid,cv,cv2,secret


def event(identity,mid,kind,number=DEST):
    raw=data(kind,raw=png(180),mime="image/png")
    raw.update(key={"id":mid,"fromMe":True,"remoteJid":number+"@s.whatsapp.net"},
               messageTimestamp=int(datetime.now(timezone.utc).timestamp()))
    return {"event":"messages.upsert","instance":identity.instancia,"sender":ROW["ownerJid"],"data":raw}


def receipt(identity,mid,status,number=DEST):
    return {"event":"messages.update","instance":identity.instancia,"sender":ROW["ownerJid"],
            "data":{"instanceId":identity.provider_id,"keyId":mid,"remoteJid":number+"@s.whatsapp.net",
                    "fromMe":True,"status":status}}


def image_ack(mid,number=DEST):
    return {"key":{"id":mid,"fromMe":True,"remoteJid":number+"@s.whatsapp.net"},
            "messageType":"imageMessage","message":{"imageMessage":{"mimetype":"image/jpeg"}}}


def test_echo_before_ack_and_receipt_never_promote_or_hide_legacy(scope,monkeypatch):
    c,identity,fresh,incoming,aid,cv,_cv2,secret=scope
    nonce=uuid4()
    with fresh() as e:
        rid,_=B.reservar(e,cv,nonce,png(),"image/png","captura.png","camera",
                         identity,confirmar=True,consentimento=True)
    with fresh() as e:
        assert E.ler_lab(e,cv)[0]["estado_lab"]=="reservado"
        ch=Q.claim(e,cv,rid,nonce,identity)
    mid="echo-before-ack"
    eco=event(identity,mid,"imageMessage")
    entregue=receipt(identity,mid,"DELIVERY_ACK")
    with incoming() as e:
        # This calls the unchanged legacy receiver with synthetic identity (config fixture
        # mocks T.verificar). Its external row is persisted independently.
        assert C.receber(e,aid,secret,eco)
        assert not E.observar(e,aid,secret,eco,identity)
        assert not E.observar(e,aid,secret,entregue,identity)
        ext=e.conn.execute(
            "SELECT id FROM wa_evo_item WHERE company_id=%s AND conta_id=%s AND id_externo=%s AND direcao='saida_externa'",
            (c.id,aid,mid)).fetchone()[0]
    with fresh() as e:
        assert E.ler_lab(e,cv)[0]["estado_lab"]=="claim_sem_prova"
        assert Q.finalizar(e,ch,identity,image_ack(mid))=="aceite_sintetico"
    # The observation helper must not even query the provider identity.
    with monkeypatch.context() as mp:
        mp.setattr(T,"verificar",lambda *_a,**_k: pytest.fail("provider query forbidden"))
        with incoming() as e:
            assert E.observar(e,aid,secret,eco,identity)
            assert E.observar(e,aid,secret,eco,identity)
            assert E.observar(e,aid,secret,entregue,identity)
            assert E.observar(e,aid,secret,receipt(identity,mid,"READ"),identity)
            assert E.observar(e,aid,secret,entregue,identity)
            assert not E.observar(e,aid,"a"*64,eco,identity)
            assert not E.observar(e,aid,"ó"*64,eco,identity)
            assert not E.observar(e,uuid4(),secret,eco,identity)
            assert not E.observar(e,aid,secret,{**eco,"sender":"1234567890@s.whatsapp.net"},identity)
            assert not E.observar(e,aid,secret,event(identity,mid,"audioMessage"),identity)
            assert not E.observar(e,aid,secret,receipt(identity,mid,"SERVER_ACK"),identity)
            assert not E.observar(e,aid,secret,receipt(identity,mid,"READ","14155550101"),identity)
            assert not E.observar(e,aid,secret,receipt(identity,"unknown","READ"),identity)
            assert not E.observar(e,aid,secret,{**eco,"data":{**eco["data"],"messageTimestamp":0}},identity)
            with pytest.raises(psycopg.errors.RaiseException,match="regressiva"),e.conn.transaction():
                e.conn.execute("UPDATE wa_evo_midia_obs_lab SET nivel=1 WHERE item_id=%s",(rid,))
    with fresh() as e:
        row=E.ler_lab(e,cv)[0]
        assert row=={"id":str(rid),"tipo":"imagem","estado_legado":"incerto","estado_lab":"aceite_sintetico",
                     "eco_candidato_lab":str(ext),"recibo_sintetico_lab":2,"entrega_real":None,"dedup_real":False}
        # The legacy read still returns both source rows, and the bytes remain
        # the actual external echo fixture, not the outbound JPEG reencoding.
        assert {x[4] for x in C.ler(e,cv)}=={rid,ext}
        assert C.arquivo_midia(e,cv,ext)==("image/png",png(180),"imagem")
        assert e.conn.execute("SELECT count(*) FROM wa_evo_recibo WHERE company_id=%s AND conta_id=%s",(c.id,aid)).fetchone()[0]==0
        assert e.conn.execute("SELECT envio_estado,id_externo,dispatch_token FROM wa_evo_item WHERE id=%s",(rid,)).fetchone()==("incerto",None,None)
        # RLS requires the active company, not merely a stale observation GUC.
        e.conn.execute("SELECT set_config('mooduo.evo_obs_lab_empresa',%s,true)",(str(uuid4()),))
        assert e.conn.execute("SELECT count(*) FROM wa_evo_midia_obs_lab").fetchone()[0]==0


def test_document_without_legacy_echo_and_conflict_remain_independent(scope):
    _c,identity,fresh,incoming,aid,_cv,cv2,secret=scope
    nonce=uuid4()
    with fresh() as e:
        rid,_=reserve(e,cv2,nonce,identity)
    with fresh() as e:
        ch=Q.claim(e,cv2,rid,nonce,identity)
    mid="document-evidence"
    number=ch.reserva.destino
    assert number=="14155550101"
    doc_ack={"key":{"id":mid,"fromMe":True,"remoteJid":number+"@s.whatsapp.net"},
             "messageType":"documentMessage","message":{"documentMessage":{"mimetype":"text/plain"}}}
    with fresh() as e:
        assert Q.finalizar(e,ch,identity,doc_ack)=="aceite_sintetico"
    eco=event(identity,mid,"documentMessage",number)
    delivered=receipt(identity,mid,"DELIVERY_ACK",number)
    with incoming() as e:
        assert not C.receber(e,aid,secret,eco)  # Existing document receive unsupported.
        assert not E.observar(e,aid,secret,eco,identity)
        assert E.observar(e,aid,secret,delivered,identity)
    with fresh() as e:
        row=E.ler_lab(e,cv2)[0]
        assert row["eco_candidato_lab"] is None and row["recibo_sintetico_lab"]==1 and row["entrega_real"] is None
    # A conflicting legacy external text can still arrive; it is never hidden
    # or conflated with the synthetic acknowledged document.
    text_event={**eco,"data":{"messageType":"conversation","key":eco["data"]["key"],
                              "messageTimestamp":eco["data"]["messageTimestamp"],"message":{"conversation":"independente"}}}
    with incoming() as e:
        assert C.receber(e,aid,secret,text_event)
        assert not E.observar(e,aid,secret,receipt(identity,mid,"READ",number),identity)
    with fresh() as e:
        row=E.ler_lab(e,cv2)[0]
        assert row["eco_candidato_lab"] is None and row["recibo_sintetico_lab"] is None
        assert row["entrega_real"] is None and row["dedup_real"] is False
        assert len(C.ler(e,cv2))==2
