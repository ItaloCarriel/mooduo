"""OAuth / RPC / PostgreSQL: only synthetic local items, never a provider call."""
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_mcp import conexoes as C, registro as R, whatsapp_incremental as WI
from mooduo.web import app as W, mcp_oauth as O, mcp_web as M
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401
from tests.test_mcp_chat_http import _autenticar, _call, _nomes
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp

NOME = R.nome_da(WI.MODELO, 'read')
FILTER = {'contatos':['+14155550123']}
ORIGIN = 'https://synthetic.invalid'
INSTANCE = 'mcp-unread-lab'


def _conta(env, qa, *, active=True, origin=ORIGIN, inst=INSTANCE):
    rid = uuid4()
    env.conn.execute("""INSERT INTO wa_evo_conta(id,company_id,conta_ref,origin,instancia,provider_id,owner_ref,ativo,vinculado_por)
                          VALUES(%s,%s,%s,%s,%s,'synthetic',%s,%s,%s)""",
                     (rid,qa.id,rid.hex*2,origin,inst,'a'*64,active,qa.user_id))
    return rid


def _conversa(env, qa, aid, number="14155550123"):
    rid=uuid4()
    env.conn.execute("INSERT INTO wa_evo_conversa(id,company_id,conta_id,contato) VALUES(%s,%s,%s,%s)",
                     (rid,qa.id,aid,number))
    return rid


def _entrada(env,qa,aid,cv,ms,*,direction='entrada',body='synthetic',media=False):
    # database-relative UUIDv7 ingest order; provider timestamp intentionally old
    rid=UUID(int=(ms<<80)|(7<<76)|(2<<62)|(uuid4().int&((1<<62)-1)))
    env.conn.execute("""INSERT INTO wa_evo_item(id,company_id,conta_id,conversa_id,direcao,chave,corpo,id_externo,criada_em)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()-interval '1 day')""",
                     (rid,qa.id,aid,cv,direction,rid.hex,body,rid.hex))
    if media:
        env.conn.execute("""INSERT INTO wa_evo_media(item_id,company_id,conta_id,conversa_id,tipo,estado)
                            VALUES(%s,%s,%s,%s,'audio','indisponivel')""", (rid,qa.id,aid,cv))
    return str(rid)


def test_incremental_oauth_scope_replay_e_revogacao(empresa_isolada,monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    qa=empresa_isolada
    monkeypatch.setattr(M,'_JANELAS',{})
    monkeypatch.delenv('MOODUO_MCP_WA_INCREMENTAL',raising=False)
    monkeypatch.setenv('MOODUO_WA_EVOLUTION_CHAT_ORIGIN',ORIGIN)
    monkeypatch.setenv('MOODUO_WA_EVOLUTION_CHAT_INSTANCE',INSTANCE)
    # Only external provider/settings are stubbed. Real native administrator, SQL
    # RLS, account binding, registered tool, OAuth consent/version and RPC dispatch.
    monkeypatch.setattr(WI.WA.EVO,'_config',lambda _env:None)
    with _admin() as conn:
        conn.execute('UPDATE core_user SET is_admin=true WHERE id=%s',(qa.user_id,))
    with db.pooled_env(user_id=qa.user_id,company_id=qa.id,company_ids=[qa.id]) as env:
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
                            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""",(qa.id,C.MODULO))
        env.conn.execute("INSERT INTO mcp_modulo_ferramentas(company_id,modulo,modo,alterado_por) VALUES(%s,%s,'leitura',%s) ON CONFLICT(company_id,modulo) DO UPDATE SET modo='leitura'",
                         (qa.id,WI.MODULO,qa.user_id))
        assert WI.MODELO not in R.contratos_disponiveis(env)
        aid=_conta(env,qa); cv=_conversa(env,qa,aid)
        similar=_conversa(env,qa,aid,"141955550123")
        previous=_conta(env,qa,active=False,inst='old-synthetic'); previous_cv=_conversa(env,qa,previous)
        now=env.conn.execute('SELECT floor(extract(epoch FROM clock_timestamp())*1000)::bigint').fetchone()[0]
        expected=[_entrada(env,qa,aid,cv,now-60000-n*1000,body='x'*1400,media=(n==1)) for n in (3,2,1)]
        excluded=[_entrada(env,qa,aid,similar,now-60000),_entrada(env,qa,aid,cv,now-60000,direction='saida_externa'),
                  _entrada(env,qa,previous,previous_cv,now-60000),_entrada(env,qa,aid,cv,now-WI.INITIAL-60000)]
    with TestClient(W.app,base_url=O.ISSUER,follow_redirects=False) as browser, TestClient(W.app,base_url=O.ISSUER,follow_redirects=False) as api:
        assert browser.post('/login',data={'login':qa.login,'senha':qa.senha}).status_code==303
        browser.post('/empresa',data={'company_id':str(qa.id)})
        cliente=api.post(O.PREFIXO+'/register',json={'redirect_uris':[O.RETORNO_CHATGPT]}).json()['client_id']
        old=_autenticar(browser,api,cliente,False)['access_token']
        assert NOME not in _nomes(api,old)
        monkeypatch.setenv('MOODUO_MCP_WA_INCREMENTAL','1')
        with db.pooled_env(user_id=qa.user_id,company_id=qa.id,company_ids=[qa.id]) as env:
            assert WI.MODELO in R.contratos_disponiveis(env)
            assert NOME not in R.gerar_modulo(env,WI.MODULO,'leitura')
            fid=R.registrar(env,WI.MODELO,'read')
            R.salvar(env,fid,True,2,{'corpo':(True,False),'contato':(False,False)},{qa.user_id})
        assert NOME not in _nomes(api,old)
        _call(api,old,NOME,FILTER,erro=True)
        tok=_autenticar(browser,api,cliente,False)['access_token']
        assert NOME in _nomes(api,tok)
        first=_call(api,tok,NOME,FILTER)
        assert [r['id'] for r in first['entradas']]==expected[:2] and first['mais']
        assert all(len(r['corpo'])==WI.MAX_CORPO and r['truncado'] and 'numero' not in r for r in first['entradas'])
        second=_call(api,tok,NOME,{**FILTER,'cursor':first['cursor']})
        assert [r['id'] for r in second['entradas']]==expected[2:] and not second['mais']
        assert second['entradas'][0]['tipo']=='audio'
        _call(api,tok,NOME,{'contatos':['+141955550123'],'cursor':first['cursor']},erro=True)
        assert no_extra(second['entradas'][0])
        # New commit with an earlier UUID within the overlap; old finished cursor
        # must include it again, while caller deduplicates the already seen IDs.
        with env_commit(qa.id) as env:
            late=_entrada(env,qa,aid,cv,now-62000,body='late synthetic')
        run=_call(api,tok,NOME,{**FILTER,'cursor':second['cursor']})
        got=[]
        for _ in range(8):
            got.extend(r['id'] for r in run['entradas'])
            if not run['mais']: break
            run=_call(api,tok,NOME,{**FILTER,'cursor':run['cursor']})
        assert late in got and not any(x in got for x in excluded)
        # Connection-specific cursor. Fresh OAuth cannot reuse the old connection's token.
        fresh=_autenticar(browser,api,cliente,False)['access_token']
        _call(api,fresh,NOME,{**FILTER,'cursor':run['cursor']},erro=True)
        with db.pooled_env(user_id=qa.user_id,company_id=qa.id,company_ids=[qa.id]) as env:
            R.salvar(env,fid,True,2,{'corpo':(False,False),'contato':(False,False)},{qa.user_id})
        assert NOME not in _nomes(api,tok)
        _call(api,tok,NOME,FILTER,erro=True)
        meta=_autenticar(browser,api,cliente,False)['access_token']
        result=_call(api,meta,NOME,FILTER)
        assert result['entradas'] and all('corpo' not in r and 'numero' not in r for r in result['entradas'])
        # Active pinned-account replacement invalidates existing cursor even though
        # the tool's field grant did not change.
        with env_commit(qa.id) as env:
            env.conn.execute('UPDATE wa_evo_conta SET ativo=false WHERE id=%s',(aid,))
            _conta(env,qa)
        _call(api,meta,NOME,{**FILTER,'cursor':result['cursor']},erro=True)
        monkeypatch.delenv('MOODUO_MCP_WA_INCREMENTAL')
        assert NOME not in _nomes(api,meta)
        _call(api,meta,NOME,FILTER,erro=True)


def no_extra(message):
    return set(message)=={'id','conversa_id','quando','tipo','corpo','truncado'}


def test_incremental_empresa_e_operador_exatos(make_env,companies,monkeypatch):
    from types import SimpleNamespace

    import pytest

    from mooduo.orm.env import AccessError
    from tests.msg_helpers import como, usuario

    garantir_modulo_mcp()
    monkeypatch.setenv('MOODUO_MCP_WA_INCREMENTAL','1')
    monkeypatch.setenv('MOODUO_WA_EVOLUTION_CHAT_ORIGIN',ORIGIN)
    monkeypatch.setenv('MOODUO_WA_EVOLUTION_CHAT_INSTANCE',INSTANCE)
    monkeypatch.setattr(WI.WA.EVO,'_config',lambda _env:None)
    monkeypatch.setattr(R,'_disponivel',lambda *_:True)
    monkeypatch.setattr(R,'conexao_do_usuario',lambda *_:True)
    monkeypatch.setattr(R,'autorizada_conexao',lambda *_:True)
    monkeypatch.setattr(R,'versao_protegida',lambda *_:'rev:synthetic')
    f={'modelo':WI.MODELO,'operacao':'read','nome':NOME,'contrato':R.CONTRATOS[WI.MODELO],
       'limite_max':10,'campos':{'corpo':(True,False),'contato':(False,False)}}
    monkeypatch.setattr(R,'ferramenta',lambda *_:f)
    cx=uuid4()
    with make_env('A',allowed='AB') as env:
        a=SimpleNamespace(id=companies['A'],user_id=usuario(env,'mcp.incremental.a',companies['A'],admin=True))
        b=SimpleNamespace(id=companies['B'],user_id=usuario(env,'mcp.incremental.b',companies['B'],admin=True))
        nonadmin=usuario(env,'mcp.incremental.common',companies['A'])
        for q in (a,b):
            env.conn.execute("INSERT INTO mcp_modulo_ferramentas(company_id,modulo,modo,alterado_por) VALUES(%s,%s,'leitura',%s) ON CONFLICT(company_id,modulo) DO UPDATE SET modo='leitura'",
                             (q.id,WI.MODULO,q.user_id))
        aa=_conta(env,a); av=_conversa(env,a,aa)
        bb=_conta(env,b,inst='other-instance'); bv=_conversa(env,b,bb)
        now=env.conn.execute('SELECT floor(extract(epoch FROM clock_timestamp())*1000)::bigint').fetchone()[0]
        id_a=_entrada(env,a,aa,av,now-60000); id_b=_entrada(env,b,bb,bv,now-60000)
        ua=como(env,a.user_id)
        result=R.executar(ua,f,FILTER,conexao=cx)
        assert [r['id'] for r in result['entradas']]==[id_a]
        ucommon=como(env,nonadmin)
        with pytest.raises(AccessError): R.executar(ucommon,f,FILTER,conexao=cx)
        ub=como(env,b.user_id,company_ids=[b.id])
        monkeypatch.setenv('MOODUO_WA_EVOLUTION_CHAT_INSTANCE','other-instance')
        with pytest.raises(ValueError,match='Cursor inválido'):
            R.executar(ub,f,{**FILTER,'cursor':result['cursor']},conexao=cx)
        assert [r['id'] for r in R.executar(ub,f,FILTER,conexao=cx)['entradas']]==[id_b]
