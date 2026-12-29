"""Synthetic cursor, scope, pagination and actual registry dispatcher tests."""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_mcp import registro as R, whatsapp_incremental as WI
from mooduo.orm.env import AccessError

NOW = 1800000000000
SCOPE = [str(uuid4()) for _ in range(5)] + ["revision:1"]
FILTER = {'contatos':['+14155550123']}


def item(ms, unique=1):
    from uuid import UUID
    return UUID(int=(ms << 80) | (7 << 76) | (2 << 62) | unique)


def test_cursor_cifrado_autenticado_e_escopo():
    w, *_ = WI._window(NOW, None)
    w['after'] = str(item(w['lo']+1))
    token = WI._seal(SCOPE, w)
    assert SCOPE[0] not in token and WI._open(token, SCOPE) == w
    for index in range(len(SCOPE)):
        wrong = SCOPE.copy(); wrong[index] += 'x'
        with pytest.raises(ValueError,match='Cursor inválido'):
            WI._open(token, wrong)
    tampered = token[:50] + ('A' if token[50] != 'A' else 'B') + token[51:]
    for bad in (tampered, 1, None, 'x'*2049, '😎'):
        with pytest.raises(ValueError,match='Cursor inválido'):
            WI._open(bad,SCOPE)


def test_janela_inicial_overlap_paginacao_e_retomada():
    w, lag, backlog = WI._window(NOW,None)
    assert not lag and not backlog and w['hi']-w['lo']==WI.INITIAL
    after = item(w['lo']+1)
    page = dict(w, after=str(after))
    assert WI._window(NOW+5000,page)[0]==page  # freeze page interval
    resumed, lag, backlog = WI._window(NOW+30*60*1000,w)
    assert resumed['lo']==w['hi']-WI.OVERLAP
    assert resumed['hi']==NOW+30*60*1000-WI.DELAY
    assert not lag and not backlog
    caught, lag, backlog = WI._window(NOW+3*60*60*1000,w)
    assert lag and backlog and caught['hi']-w['hi']==WI.WINDOW
    with pytest.raises(ValueError,match='Cursor inválido'):
        WI._window(NOW+WI.RETENTION+1,w)


@pytest.mark.parametrize('op',['search','create','write'])
def test_contrato_exclusivo_leitura(monkeypatch,op):
    monkeypatch.setenv('MOODUO_MCP_WA_INCREMENTAL','1')
    monkeypatch.setattr(WI.WA,'disponivel',lambda *_:True)
    assert not WI.disponivel(None,op)
    assert R.CONTRATOS[WI.MODELO].operacoes==('read',)
    assert not R.CONTRATOS[WI.MODELO].geradores
    assert R.protegido(WI.MODELO)


class Conn:
    def __init__(self, rows): self.rows=rows; self.calls=[]
    def execute(self, sql, params=()):
        self.calls.append((sql,params))
        assert sql.lstrip().startswith('SELECT')
        if 'clock_timestamp' in sql:
            return SimpleNamespace(fetchone=lambda:(NOW,))
        assert 'i.direcao=\'entrada\'' in sql and 'i.company_id=%s AND i.conta_id=%s' in sql
        assert 'm.dados' not in sql and 'id_externo' not in sql
        assert 'c.contato=ANY(%s)' in sql and params[-4]==['14155550123']
        return SimpleNamespace(fetchall=lambda:self.rows)


@pytest.fixture
def fixture_run(monkeypatch):
    monkeypatch.setenv('MOODUO_MCP_WA_INCREMENTAL','1')
    monkeypatch.setattr(WI.WA,'disponivel',lambda *_:True)
    monkeypatch.setattr(R,'_disponivel',lambda *_:True)
    monkeypatch.setattr(R,'conexao_do_usuario',lambda *_:True)
    auth={'ok':True}
    monkeypatch.setattr(R,'autorizada_conexao',lambda *_:auth['ok'])
    monkeypatch.setattr(R,'versao_protegida',lambda *_:'rev:1')
    aid, convo, uid, cid, connection= [uuid4() for _ in range(5)]
    account=(aid,'a'*64,'b'*64,'synthetic',datetime.now(timezone.utc))
    monkeypatch.setattr(WI.WA.EVO,'_conta',lambda *_:account)
    rows=[(item(NOW-60000,n),convo,datetime.now(timezone.utc),None,'synthetic',False,'14155550123') for n in (1,2,3)]
    f={'modelo':WI.MODELO,'operacao':'read','nome':R.nome_da(WI.MODELO,'read'),'contrato':R.CONTRATOS[WI.MODELO],
       'limite_max':2,'campos':{'corpo':(True,False),'contato':(False,False)}}
    monkeypatch.setattr(R,'ferramenta',lambda *_:f)
    env=SimpleNamespace(company_id=cid,user_id=uid,conn=Conn(rows))
    return env,f,connection,auth


def test_registry_exec_paginas_e_limites(fixture_run):
    env,f,conexao,_=fixture_run
    result=R.executar(env,f,FILTER,conexao=conexao)
    assert len(result['entradas'])==2 and result['mais']
    assert all('corpo' in r and 'numero' not in r for r in result['entradas'])
    assert env.conn.calls[-1][1][-1]==3  # one bounded lookahead
    d=R.definicao(f)
    assert d['annotations']['readOnlyHint'] and not d['annotations']['openWorldHint']
    assert d['inputSchema']['properties']['limite']['maximum']==2
    for invalid in ({'limite':3},{'limite':True},{'company_id':'x'},{'cursor':None}):
        with pytest.raises(ValueError): R.executar(env,f,{**FILTER,**invalid},conexao=conexao)
    with pytest.raises(ValueError,match='Cursor inválido'):
        R.executar(env,f,{**FILTER,'cursor':result['cursor']},conexao=uuid4())
    env.conn.rows=env.conn.rows[2:]
    last=R.executar(env,f,{**FILTER,'cursor':result['cursor']},conexao=conexao)
    assert len(last['entradas'])==1 and not last['mais']


def test_gate_e_revogacao(fixture_run,monkeypatch):
    env,f,conexao,auth=fixture_run
    monkeypatch.delenv('MOODUO_MCP_WA_INCREMENTAL',raising=False)
    with pytest.raises(AccessError): R.executar(env,f,FILTER,conexao=conexao)
    monkeypatch.setenv('MOODUO_MCP_WA_INCREMENTAL','1')
    auth['ok']=False
    with pytest.raises(AccessError): R.executar(env,f,FILTER,conexao=conexao)
    assert not env.conn.calls
    auth['ok']=True
    checks=iter([True,False])
    monkeypatch.setattr(R,'autorizada_conexao',lambda *_:next(checks))
    with pytest.raises(AccessError): R.executar(env,f,FILTER,conexao=conexao)


@pytest.mark.parametrize('bad',[None,[],['+14155550123']*2,['14155550123'],['+1 4155550123'],['+01234567'],['+123456'],['+14155550123x'],['+14155550123\n'],['+14155550123']*6])
def test_contatos_exatos(bad):
    with pytest.raises(ValueError): WI._contatos(bad)


def test_contatos_sem_normalizacao_e_cursor_nao_muda_filtro(fixture_run):
    env,f,conexao,_=fixture_run
    assert WI._contatos(['+14155550123','+141955550123'])==['14155550123','141955550123']
    result=R.executar(env,f,FILTER,conexao=conexao)
    with pytest.raises(ValueError,match='Cursor inválido'):
        R.executar(env,f,{'contatos':['+141955550123'],'cursor':result['cursor']},conexao=conexao)
