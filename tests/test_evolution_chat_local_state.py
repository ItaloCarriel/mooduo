"""Synthetic PostgreSQL tests for actual local read state and per-user RLS."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege, RaiseException, UniqueViolation

from mooduo import db
from mooduo.addons.mooduo_whatsapp import evolution_chat_local_state as state
from mooduo.addons.mooduo_whatsapp.evolution_chat import ChatErro
from mooduo.orm import Environment
from tests.msg_helpers import como, usuario, voltar

ORIGIN = "https://synthetic.invalid"
INSTANCE = "lab-unread"


def account(env, cid, uid, *, active=True, instance=INSTANCE):
    aid = uuid4()
    env.conn.execute("""INSERT INTO wa_evo_conta(id,company_id,conta_ref,origin,instancia,provider_id,owner_ref,ativo,vinculado_por)
                      VALUES(%s,%s,%s,%s,%s,'synthetic',%s,%s,%s)""",
                     (aid,cid,aid.hex*2,ORIGIN,instance,'a'*64,active,uid))
    return aid


def conversation(env,cid,aid,phone="14155550123"):
    cv = uuid4()
    env.conn.execute("INSERT INTO wa_evo_conversa(id,company_id,conta_id,contato) VALUES(%s,%s,%s,%s)", (cv,cid,aid,phone))
    return cv


def message(env,cid,aid,cv,direction="entrada",stamp="2026-12-01T00:00:00Z",mid=None):
    item = uuid4()
    env.conn.execute("""INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,id_externo,criada_em)
                      VALUES(%s,%s,%s,%s,%s,%s,'synthetic',%s,%s)""",
                     (item,cid,aid,cv,direction,mid or item.hex,mid or item.hex,stamp))
    return item


def setup(monkeypatch):
    # Other tests cover production pin/provider/settings; here keep _admin/_conta/_conversa real.
    monkeypatch.setattr(state.chat,"_config",lambda _env:None)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN",ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE",INSTANCE)


def test_state_lacuna_replay_ordem_escopo_rls(make_env,companies,monkeypatch):
    setup(monkeypatch)
    cid, other = companies['A'],companies['B']
    with make_env('A',allowed='AB') as env:
        a=usuario(env,'evo.unread.a',cid,admin=True)
        b=usuario(env,'evo.unread.b',cid,admin=True)
        common=usuario(env,'evo.unread.common',cid)
        foreign=usuario(env,'evo.unread.foreign',other,admin=True)
        aid=account(env,cid,a)
        old=account(env,cid,a,active=False,instance='old-unread')
        fa=account(env,other,foreign,instance='foreign-unread')
        cv=conversation(env,cid,aid)
        cv2=conversation(env,cid,aid,'14155550124')
        archived=conversation(env,cid,old)
        foreign_cv=conversation(env,other,fa)
        foreign_item=message(env,other,fa,foreign_cv)
        archived_item=message(env,cid,old,archived)
        wrong_item=message(env,cid,aid,cv2)
        oldest=message(env,cid,aid,cv,stamp='2026-12-02T00:00:00Z')
        newest=[message(env,cid,aid,cv) for _ in range(100)]
        out=message(env,cid,aid,cv,'saida_externa')
        e=como(env,a)
        assert state.resumir(e,[cv,cv2,archived,foreign_cv])=={
            str(cv):{'favorita':False,'nao_lidas':101},str(cv2):{'favorita':False,'nao_lidas':1}}
        assert e.conn.execute('SELECT count(*) FROM wa_evo_conversa_usuario').fetchone()[0]==0
        state.marcar_visiveis(e,cv,newest)
        assert state.resumir(e,[cv])[str(cv)]['nao_lidas']==1
        assert e.conn.execute('SELECT cursor_local FROM wa_evo_conversa_usuario').fetchone()[0]==0
        assert e.conn.execute('SELECT count(*) FROM wa_evo_entrada_vista').fetchone()[0]==100
        state.favoritar(e,cv,True)
        state.favoritar(e,cv,True)
        for rejected in (foreign_item,archived_item,wrong_item,out,uuid4()):
            with pytest.raises(ChatErro): state.marcar_visiveis(e,cv,[oldest,rejected])
        for rejected in (archived,foreign_cv,uuid4()):
            with pytest.raises(ChatErro): state.favoritar(e,rejected,True)
        assert state.resumir(e,[cv])[str(cv)]=={'favorita':True,'nao_lidas':1}
        e2=como(env,b)
        assert state.resumir(e2,[cv])[str(cv)]=={'favorita':False,'nao_lidas':101}
        assert e2.conn.execute('SELECT count(*) FROM wa_evo_conversa_usuario').fetchone()[0]==0
        with pytest.raises(InsufficientPrivilege),e2.conn.transaction():
            e2.conn.execute("""INSERT INTO wa_evo_conversa_usuario(company_id,conta_id,conversa_id,user_id)
                            VALUES(%s,%s,%s,%s)""",(cid,aid,cv2,a))
        e=como(env,a)
        state.marcar_visiveis(e,cv,[oldest])
        assert state.resumir(e,[cv])[str(cv)]['nao_lidas']==0
        assert e.conn.execute('SELECT count(*) FROM wa_evo_entrada_vista').fetchone()[0]==0
        cursor=e.conn.execute('SELECT cursor_local FROM wa_evo_conversa_usuario').fetchone()[0]
        assert cursor>0
        # Backdated arrival cannot land below the cursor. Repeated acknowledgements
        # of old snapshots must not clear it; repeated provider ID is still rejected.
        late=message(e,cid,aid,cv,stamp='2026-11-01T00:00:00Z')
        assert e.conn.execute('SELECT ordem_local FROM wa_evo_item WHERE id=%s',(late,)).fetchone()[0]>cursor
        with pytest.raises(UniqueViolation),e.conn.transaction():
            message(e,cid,aid,cv,mid=late.hex)
        state.marcar_visiveis(e,cv,newest)
        assert state.resumir(e,[cv])[str(cv)]['nao_lidas']==1
        state.marcar_visiveis(e,cv,[late])
        assert state.resumir(e,[cv])[str(cv)]['nao_lidas']==0
        with pytest.raises(RaiseException), e.conn.transaction():
            e.conn.execute('UPDATE wa_evo_item SET ordem_local=1 WHERE id=%s',(late,))
        state.favoritar(e,cv,False)
        assert state.resumir(e,[cv])[str(cv)]=={'favorita':False,'nao_lidas':0}
        e3=como(env,common)
        with pytest.raises(ChatErro): state.resumir(e3,[cv])
        e=como(env,a)
        e.conn.execute('UPDATE core_user SET ativo=false WHERE id=%s',(a,))
        with pytest.raises(ChatErro): state.marcar_visiveis(e,cv,[oldest])
        # Current user setting is transaction-local; no user can read private state
        # through the inbound webhook's no-user context.
        voltar(env)
        assert env.conn.execute('SELECT count(*) FROM wa_evo_conversa_usuario').fetchone()[0]==0
        for table in ('wa_evo_conversa_usuario','wa_evo_entrada_vista'):
            assert env.conn.execute('SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass',(table,)).fetchone()==(True,True)


def test_ingestao_concorrente_ordem_commit(make_env,companies,monkeypatch):
    """Two real transaction connections contend for one conversation's ingestion lock."""
    setup(monkeypatch)
    cid=companies['A']
    # Persist transient isolated fixture just for visibility across connections.
    with make_env('A',allowed='A',rollback=False) as env:
        uid=usuario(env,'evo.unread.concurrent',cid,admin=True)
        aid=account(env,cid,uid,active=False,instance='unread-concurrent')
        cv=conversation(env,cid,aid)
    started=Event()
    pid=[]
    def second():
        with db.connect() as conn,conn.transaction():
            e=Environment(conn,user_id=None,company_id=cid,company_ids=[cid])
            e.apply_db_context()
            conn.execute("SET LOCAL lock_timeout='8s'")
            pid.append(conn.execute('SELECT pg_backend_pid()').fetchone()[0])
            started.set()
            i=message(e,cid,aid,cv)
            return conn.execute('SELECT ordem_local FROM wa_evo_item WHERE id=%s',(i,)).fetchone()[0]
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with make_env('A',allowed='A',rollback=False) as env:
                i=message(env,cid,aid,cv)
                ordinal=env.conn.execute('SELECT ordem_local FROM wa_evo_item WHERE id=%s',(i,)).fetchone()[0]
                f=executor.submit(second)
                assert started.wait(5)
                deadline=monotonic()+5
                while monotonic()<deadline and not env.conn.execute('SELECT cardinality(pg_blocking_pids(%s))>0',(pid[0],)).fetchone()[0]:
                    sleep(.02)
                assert env.conn.execute('SELECT cardinality(pg_blocking_pids(%s))>0',(pid[0],)).fetchone()[0]
                assert not f.done()
            assert f.result(timeout=10)>ordinal
    finally:
        with make_env('A',allowed='A',rollback=False) as env:
            env.conn.execute('DELETE FROM wa_evo_item WHERE company_id=%s AND conta_id=%s',(cid,aid))
            env.conn.execute('DELETE FROM wa_evo_conversa WHERE company_id=%s AND conta_id=%s',(cid,aid))
            env.conn.execute('DELETE FROM wa_evo_conta WHERE company_id=%s AND id=%s',(cid,aid))

            env.conn.execute("DELETE FROM core_user WHERE id=%s",(uid,))
