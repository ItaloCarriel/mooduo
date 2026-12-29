"""Real candidate ledger schema, synthetic fixtures only. No dispatch or network."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from mooduo.orm import Environment
from tests import evolution_real_attachment_lab as L
from tests.msg_helpers import como, usuario
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401
from tests.test_evolution_chat_cancelamento import config, set_config
from tests.test_evolution_chat_transport import DEST


def reserve(e, cv, nonce, ident, *, consentimento=True, dados=b"synthetic"):
    return L.reservar(e, cv, nonce, dados, "text/plain", "arquivo.txt", "arquivo",
                      ident, confirmar=True, consentimento=consentimento)


def test_real_typed_reservation_blocks_legacy_binary_and_preserves_text(make_env, companies, monkeypatch):
    cid = companies["A"]
    ident = config(monkeypatch, cid)
    monkeypatch.setenv("MOODUO_TEST_EVOLUTION_REAL_LEDGER", "1")
    with make_env("A", allowed="AB") as env:
        set_config(env)
        admin = usuario(env, "evo.typed.lab.admin", cid, admin=True)
        normal = usuario(env, "evo.typed.lab.normal", cid)
        e = como(env, admin)
        aid = C.vincular(e, confirmar=True)
        cv = C.iniciar_numero(e, DEST)
        nonce = uuid4()
        with pytest.raises(C.ChatErro):
            reserve(como(env, normal), cv, nonce, ident)
        e.apply_db_context()
        with pytest.raises(M.AnexoErro, match="primeiro contato"):
            reserve(e, cv, nonce, ident, consentimento=False)
        rid, status = reserve(e, cv, nonce, ident)
        assert status == "incerto"
        assert reserve(e, cv, nonce, ident) == (rid, status)
        with pytest.raises(M.AnexoErro, match="Nonce"):
            reserve(e, cv, nonce, ident, dados=b"different")
        with pytest.raises(C.ChatErro, match="Identificador"):
            C.reservar(e, cv, nonce, "Documento", consentimento=True)
        with pytest.raises(C.TentativaPendente):
            C.reservar(e, cv, uuid4(), "nova", consentimento=True)
        # Force the deferred constraint now; actual commit is covered below.
        env.conn.execute("SET CONSTRAINTS wa_evo_saida_anexo_obrigatorio IMMEDIATE")
        env.conn.execute("SET CONSTRAINTS wa_evo_saida_anexo_obrigatorio DEFERRED")
        # Same exact SQL predicate of the pre-migration legacy binary: DB veto,
        # without calling provider.verificar or provider.enviar.
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute(
                """UPDATE wa_evo_item SET disparada_em=clock_timestamp(),dispatch_token=%s
                   WHERE company_id=%s AND conta_id=%s AND id=%s AND conversa_id=%s AND autor=%s AND direcao='saida'
                   AND envio_estado='incerto' AND disparada_em IS NULL AND dispatch_token IS NULL RETURNING corpo""",
                (uuid4(),cid,aid,rid,cv,admin))
        with pytest.raises(psycopg.errors.RaiseException), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_item SET tipo_saida='texto' WHERE id=%s",(rid,))
        with pytest.raises(psycopg.errors.RaiseException), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_item SET chave=%s WHERE id=%s",(str(uuid4()),rid))
        with pytest.raises(psycopg.errors.RaiseException), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_saida_anexo SET dados=%s WHERE item_id=%s",(b"edit",rid))
        assert C._claim(e, cv, rid) is None
        assert env.conn.execute("SELECT dispatch_token,id_externo,envio_estado FROM wa_evo_item WHERE id=%s",
                                (rid,)).fetchone() == (None,None,"incerto")
        # Invalid companion cannot be committed with a bare placeholder.
        missing = uuid4()
        with pytest.raises(psycopg.errors.RaiseException, match="exige anexo"), env.conn.transaction():
            env.conn.execute(
                """INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,autor,envio_estado,tipo_saida)
                   VALUES(%s,%s,%s,%s,'saida',%s,'Documento',%s,'incerto','documento')""",
                (missing,cid,aid,cv,str(uuid4()),admin))
            env.conn.execute("SET CONSTRAINTS wa_evo_saida_anexo_obrigatorio IMMEDIATE")
        assert env.conn.execute("SELECT 1 FROM wa_evo_item WHERE id=%s",(missing,)).fetchone() is None
        # Existing cancellation writes the native immutable audit row and never dispatches.
        assert C.cancelar_tentativa(e, cv, rid, rid, modo="antes_disparo", confirmar=True)
        assert env.conn.execute("SELECT envio_estado FROM wa_evo_item WHERE id=%s",(rid,)).fetchone()[0] == "nao_enviado"
        assert env.conn.execute("SELECT motivo FROM wa_evo_cancelamento WHERE item_id=%s",(rid,)).fetchone()[0] == "antes_disparo"
        text_rid,_ = C.reservar(e, cv, uuid4(), "Mensagem texto", consentimento=False)
        claim = C._claim(e, cv, text_rid)  # synthetic identity, no POST
        assert claim.body == "Mensagem texto"
        # Existing RLS context with another active company hides the bytes.
        b = Environment(env.conn,user_id=None,company_id=companies["B"],company_ids=[companies["B"]])
        b.apply_db_context()
        env.conn.execute("SELECT set_config('mooduo.evo_saida_empresa',%s,true)",(str(companies["B"]),))
        assert env.conn.execute("SELECT count(*) FROM wa_evo_saida_anexo").fetchone()[0] == 0
        e.apply_db_context()
        L.escopo(e)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_saida_anexo").fetchone()[0] == 1
        monkeypatch.delenv("MOODUO_TEST_EVOLUTION_REAL_LEDGER")
        with pytest.raises(M.AnexoErro, match="desativado"):
            reserve(e, cv, uuid4(), ident)


def test_real_ledger_cross_type_nonce_concurrent_and_atomic_commit(empresa_isolada, monkeypatch):
    c = empresa_isolada
    ident = config(monkeypatch,c.id)
    monkeypatch.setenv("MOODUO_TEST_EVOLUTION_REAL_LEDGER","1")
    with _admin() as admin:
        admin.execute("UPDATE core_user SET is_admin=true WHERE id=%s",(c.user_id,))
    def fresh():
        return db.pooled_env(user_id=c.user_id,company_id=c.id,company_ids=[c.id])
    with fresh() as e:
        set_config(e)
        aid = C.vincular(e, confirmar=True)
        cv = C.iniciar_numero(e,DEST)
    nonce = uuid4()
    barrier = Barrier(2)
    def text_reserve():
        barrier.wait(timeout=10)
        try:
            with fresh() as e:
                return C.reservar(e,cv,nonce,"Documento",consentimento=True)
        except C.ChatErro as err:
            return str(err)
    def media_reserve():
        barrier.wait(timeout=10)
        try:
            with fresh() as e:
                return reserve(e,cv,nonce,ident)
        except M.AnexoErro as err:
            return str(err)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(fn) for fn in (text_reserve,media_reserve)]
        outcomes = [f.result(timeout=30) for f in results]
    assert sum(isinstance(x,tuple) for x in outcomes)==1
    assert sum(isinstance(x,str) for x in outcomes)==1
    with fresh() as e:
        L.escopo(e)
        item = e.conn.execute(
            """SELECT id,tipo_saida FROM wa_evo_item WHERE company_id=%s AND conta_id=%s AND direcao='saida' AND chave=%s""",
            (c.id,aid,str(nonce))).fetchone()
        assert item is not None
        attached = e.conn.execute("SELECT count(*) FROM wa_evo_saida_anexo WHERE item_id=%s",(item[0],)).fetchone()[0]
        assert attached == (1 if item[1]=="documento" else 0)
        C.cancelar_tentativa(e,cv,item[0],item[0],modo="antes_disparo",confirmar=True)
    # Verify an attachment definitely commits, independently of which race won.
    with fresh() as e:
        rid,_ = reserve(e,cv,uuid4(),ident)
    with fresh() as e:
        L.escopo(e)
        assert e.conn.execute("SELECT tipo,sha256 FROM wa_evo_saida_anexo WHERE item_id=%s",(rid,)).fetchone()[0]=="documento"
        # The legacy text claim may be reached by an old process; it is still rejected before POST.
        monkeypatch.setattr(T,"verificar",lambda *_a,**_k: pytest.fail("unexpected provider call"))
        assert C._claim(e,cv,rid) is None
