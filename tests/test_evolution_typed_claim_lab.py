"""PostgreSQL lab for typed claim/ACK fences. Never calls Evolution."""
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests import evolution_typed_claim_lab as L
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401
from tests.test_evolution_chat_cancelamento import config, set_config
from tests.test_evolution_chat_transport import DEST
from tests.test_evolution_real_attachment_lab import reserve


@pytest.fixture()
def scope(empresa_isolada, monkeypatch):
    c=empresa_isolada
    identity=config(monkeypatch,c.id)
    monkeypatch.setenv("MOODUO_TEST_EVOLUTION_REAL_LEDGER","1")
    monkeypatch.setenv("MOODUO_TEST_EVOLUTION_TYPED_CLAIM","1")
    with _admin() as admin:
        admin.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(c.user_id,))
    def fresh():
        return db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id])
    with fresh() as e:
        set_config(e)
        aid=C.vincular(e,confirmar=True)
        cv=C.iniciar_numero(e,DEST)
        cv2=C.iniciar_numero(e,"+14155550101")
        cv3=C.iniciar_numero(e,"+14155550102")
    # No provider method may be called by this experimental claim path.
    monkeypatch.setattr(T,"verificar",lambda *_a,**_k: pytest.fail("provider call forbidden"))
    return c,identity,fresh,aid,cv,cv2,cv3


def ack(mid="typed-synthetic",number=DEST):
    return {"key":{"id":mid,"fromMe":True,"remoteJid":number+"@s.whatsapp.net"},
            "messageType":"documentMessage","message":{"documentMessage":{"mimetype":"text/plain"}}}


def test_claim_requires_distinct_commits_and_legacy_cannot_cancel_or_send(scope):
    c,identity,fresh,aid,cv,_cv2,_cv3=scope
    nonce=uuid4()
    with fresh() as e:
        rid,_=reserve(e,cv,nonce,identity)
        with pytest.raises(psycopg.errors.RaiseException,match="comitada"),e.conn.transaction():
            L.claim(e,cv,rid,nonce,identity)
    # No GUC opt-in: even a direct SQL claimant is rejected in the test DB.
    with fresh() as e:
        with pytest.raises(psycopg.errors.RaiseException,match="laboratorio"),e.conn.transaction():
            e.conn.execute("UPDATE wa_evo_item SET midia_token=%s,midia_claim_em=clock_timestamp() WHERE id=%s",
                           (uuid4(),rid))
        with pytest.raises(M.AnexoErro):
            L.claim(e,cv,rid,uuid4(),identity)
        with pytest.raises(M.AnexoErro):
            L.claim(e,cv,rid,nonce,replace(identity,conta_ref="0"*64))
        ch=L.claim(e,cv,rid,nonce,identity)
        assert ch and ch.reserva.item==rid and ch.reserva.nonce==nonce
        assert ch.url_offline==identity.origin+"/message/sendMedia/"+identity.instancia
        assert base64.b64decode(ch.payload_offline["media"])==b"synthetic"
        assert L.claim(e,cv,rid,nonce,identity) is None
        # Even a synthetically supplied valid ACK may not be recorded in the claim transaction.
        with pytest.raises(psycopg.errors.RaiseException,match="sem commit"),e.conn.transaction():
            L.finalizar(e,ch,identity,ack())
    with fresh() as e:
        assert C._claim(e,cv,rid) is None
        with pytest.raises(psycopg.errors.CheckViolation),e.conn.transaction():
            e.conn.execute(
                """UPDATE wa_evo_item SET disparada_em=clock_timestamp(),dispatch_token=%s
                   WHERE company_id=%s AND conta_id=%s AND id=%s AND conversa_id=%s AND autor=%s AND direcao='saida'
                   AND envio_estado='incerto' AND disparada_em IS NULL AND dispatch_token IS NULL RETURNING corpo""",
                (uuid4(),c.id,aid,rid,cv,c.user_id))
        with pytest.raises(psycopg.errors.CheckViolation),e.conn.transaction():
            e.conn.execute(
                """INSERT INTO wa_evo_cancelamento(item_id,company_id,conta_id,conversa_id,autor,nonce,motivo)
                   VALUES(%s,%s,%s,%s,%s,%s,'antes_disparo')""",(rid,c.id,aid,cv,c.user_id,rid))
        with pytest.raises(M.AnexoErro):
            L.finalizar(e,replace(ch,token=uuid4()),identity,ack())
        with pytest.raises(M.AnexoErro):
            L.finalizar(e,replace(ch,reserva=replace(ch.reserva,sha256="0"*64)),identity,ack())
        assert L.finalizar(e,ch,identity,ack())=="aceite_sintetico"
    with fresh() as e:
        assert L.claim(e,cv,rid,nonce,identity) is None
        with pytest.raises(M.AnexoErro):
            L.finalizar(e,ch,identity,ack())
        row=e.conn.execute(
            """SELECT envio_estado,disparada_em,dispatch_token,id_externo,midia_ack_id,midia_terminal_em
               FROM wa_evo_item WHERE id=%s""",(rid,)).fetchone()
        assert row[:5]==("incerto",None,None,None,"typed-synthetic") and row[5] is not None
        # The legacy runtime cannot interpret this synthetic evidence as released or delivered.
        with pytest.raises(C.TentativaPendente):
            C.reservar(e,cv,uuid4(),"nova",consentimento=True)


def test_concurrent_claim_unknown_terminal_and_crash_never_retry(scope):
    _c,identity,fresh,_aid,cv,cv2,_cv3=scope
    nonce=uuid4()
    with fresh() as e:
        rid,_=reserve(e,cv,nonce,identity)
    barrier=Barrier(2)
    def claim_once():
        barrier.wait(timeout=10)
        with fresh() as e:
            return L.claim(e,cv,rid,nonce,identity)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(claim_once) for _ in range(2)]
        results=[f.result(timeout=30) for f in fs]
    assert sum(x is not None for x in results)==1
    ch=next(x for x in results if x is not None)
    with fresh() as e:
        assert L.finalizar(e,ch,identity,ack(number="14155550101"))=="incerto"
    with fresh() as e:
        assert L.claim(e,cv,rid,nonce,identity) is None
        with pytest.raises(M.AnexoErro):
            L.finalizar(e,ch,identity,ack())
        row=e.conn.execute("SELECT midia_terminal_em,midia_ack_id FROM wa_evo_item WHERE id=%s",(rid,)).fetchone()
        assert row[0] is not None and row[1] is None
    nonce2=uuid4()
    with fresh() as e:
        rid2,_=reserve(e,cv2,nonce2,identity)
    with fresh() as e:
        assert L.claim(e,cv2,rid2,nonce2,identity)
    # Simulated crash after durable claim: absolutely no second claim or terminal inference.
    with fresh() as e:
        assert L.claim(e,cv2,rid2,nonce2,identity) is None
        row=e.conn.execute("SELECT midia_token,midia_terminal_em,midia_ack_id FROM wa_evo_item WHERE id=%s",(rid2,)).fetchone()
        assert row[0] is not None and row[1:] == (None,None)


def test_provider_id_unique_across_text_and_typed_ack(scope):
    c,identity,fresh,aid,cv,cv2,_cv3=scope
    # Model an already accepted text on the same account without sending it.
    with fresh() as e:
        rid_text,_=C.reservar(e,cv,uuid4(),"Texto",consentimento=True)
        e.conn.execute(
            """UPDATE wa_evo_item SET disparada_em=statement_timestamp(),dispatch_token=%s,
                    dispatch_terminado_em=statement_timestamp(),id_externo='shared-id',envio_estado='aceito'
               WHERE id=%s AND company_id=%s AND conta_id=%s""",(uuid4(),rid_text,c.id,aid))
    nonce=uuid4()
    with fresh() as e:
        rid,_=reserve(e,cv2,nonce,identity)
    with fresh() as e:
        ch=L.claim(e,cv2,rid,nonce,identity)
    # International numbers must carry '+' on reservation. Otherwise the
    # Brazilian normalization adds 55 and this ACK is rejected before SQL.
    assert ch.reserva.destino == "14155550101"
    resposta = ack("shared-id",ch.reserva.destino)
    assert M.confirmar_ack(ch.reserva,resposta) == "shared-id"
    with fresh() as e:
        assert e.conn.execute("SELECT id_externo FROM wa_evo_item WHERE id=%s",(rid_text,)).fetchone() == ("shared-id",)
        with pytest.raises(psycopg.errors.UniqueViolation),e.conn.transaction():
            L.finalizar(e,ch,identity,resposta)
        assert e.conn.execute("SELECT midia_terminal_em,midia_ack_id FROM wa_evo_item WHERE id=%s",(rid,)).fetchone()==(None,None)
    with fresh() as e:
        assert L.finalizar(e,ch,identity,None)=="incerto"
        assert L.claim(e,cv2,rid,nonce,identity) is None


def test_provider_id_cross_type_concurrent(scope):
    """Two PostgreSQL sessions cannot commit the same ID across text and media."""
    c,identity,fresh,aid,cv,cv2,_cv3=scope
    with fresh() as e:
        rid_text,_=C.reservar(e,cv,uuid4(),"Texto concorrente",consentimento=True)
    nonce=uuid4()
    with fresh() as e:
        rid,_=reserve(e,cv2,nonce,identity)
    with fresh() as e:
        ch=L.claim(e,cv2,rid,nonce,identity)
    assert ch.reserva.destino == "14155550101"
    resposta=ack("race-shared-id",ch.reserva.destino)
    assert M.confirmar_ack(ch.reserva,resposta) == "race-shared-id"
    barrier=Barrier(2)

    def finish_text():
        barrier.wait(timeout=10)
        try:
            with fresh() as e:
                row=e.conn.execute(
                    """UPDATE wa_evo_item SET disparada_em=statement_timestamp(),dispatch_token=%s,
                            dispatch_terminado_em=statement_timestamp(),id_externo='race-shared-id',envio_estado='aceito'
                       WHERE id=%s AND company_id=%s AND conta_id=%s AND tipo_saida='texto'
                         AND envio_estado='incerto' AND dispatch_token IS NULL RETURNING id""",
                    (uuid4(),rid_text,c.id,aid)).fetchone()
                assert row == (rid_text,)
            return "texto"
        except psycopg.errors.UniqueViolation:
            return "duplicado"

    def finish_media():
        barrier.wait(timeout=10)
        try:
            with fresh() as e:
                assert L.finalizar(e,ch,identity,resposta) == "aceite_sintetico"
            return "midia"
        except psycopg.errors.UniqueViolation:
            return "duplicado"

    with ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(fn) for fn in (finish_text,finish_media)]
        resultados=[f.result(timeout=30) for f in fs]
    assert resultados.count("duplicado")==1
    assert resultados.count("texto")+resultados.count("midia")==1
    with fresh() as e:
        assert e.conn.execute(
            """SELECT count(*) FROM wa_evo_item WHERE company_id=%s AND conta_id=%s AND direcao='saida'
               AND coalesce(id_externo,midia_ack_id)='race-shared-id'""",(c.id,aid)).fetchone()[0]==1
        row=e.conn.execute(
            "SELECT disparada_em,dispatch_token,id_externo,envio_estado FROM wa_evo_item WHERE id=%s",
            (rid,)).fetchone()
        assert row==(None,None,None,"incerto")
