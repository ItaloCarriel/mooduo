"""Uma abertura monetária só é confirmada com partida contábil nativa exata."""
from decimal import Decimal
from uuid import uuid4
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor

import pytest

from mooduo import db
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L, regras_contabeis as R
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_pos_base import caixa as C, terminal as T
from mooduo.addons.mooduo_settings import sequencia as S
from mooduo.orm import AccessError
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa


@pytest.fixture()
def preparado(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        R.semear_empresa(env)
        d, c = R.contas_da_regra(env, "pdv_suprimento")
        assert d and c
        F.diario(env, "lancamento")
        S.obter(env, "fin.movimento.lancamento")
        cx = [_caixa(env, "outros").id for _ in range(3)]
        ids = (d.id, c.id)
    with _admin() as adm:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid = uuid4()
        adm.execute("INSERT INTO acesso_grupo(id,nome,categoria) VALUES (%s,%s,'pdv')",
                    (gid, f"QA caixa {gid}"))
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,gid))
        for model, criar in (("fin.caixa",False),("fin.sessao_caixa",True),("fin.movimento_caixa",True),
                             ("pgto.forma",False),("pos.terminal",False)):
            adm.execute("""INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_create)
                VALUES (%s,%s,%s,true,%s)""",(uuid4(),gid,model,criar))
        for model in ("fin.movimento","fin.movimento_linha","fin.conta","fin.regra_contabil","fin.diario"):
            adm.execute("INSERT INTO acesso_permissao(id,grupo_id,model) VALUES (%s,%s,%s)",(uuid4(),gid,model))
        assert adm.execute("SELECT is_admin FROM core_user WHERE id=%s", (uid,)).fetchone() == (False,)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    try:
        yield cid, uid, cx, ids
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_grupo WHERE id=%s",(gid,))


def snapshot(cid):
    with _admin() as adm:
        return {t: adm.execute(f"SELECT count(*) FROM {t} WHERE company_id=%s", (cid,)).fetchone()[0]
                for t in ("fin_sessao_caixa", "fin_movimento_caixa", "fin_movimento", "fin_movimento_linha",
                          "fin_parcela", "fin_regra_contabil", "fin_diario", "sync_outbox")}


def sequencia(cid):
    with _admin() as adm:
        return adm.execute("""SELECT id,proximo,periodo_atual FROM settings_sequencia
            WHERE company_id=%s AND codigo='fin.movimento.lancamento'""",(cid,)).fetchall()


@pytest.mark.parametrize("rota", ["controle_sem_vinculo", "controle_vinculado", "pdv_vinculado"])
def test_abertura_monetaria_nativa_com_contabilizacao_web(web_qa, preparado, rota):
    cid, uid, caixas, contas = preparado
    token = None
    if rota != "controle_sem_vinculo":
        token = T.novo_token()
        with env_commit(cid) as env:
            terminal = T.registrar_terminal(env, token)
            T.vincular(env, terminal.id, caixas[0])
        web_qa.cookies.set(T.COOKIE, token)
    antes = snapshot(cid)
    seq_antes = sequencia(cid)
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert not env.acesso.pode("fin.movimento", "create")
    url = "/pdv/abrir" if rota.startswith("pdv_") else f"/pdv/controle/{caixas[0]}/abrir"
    r = web_qa.post(url, data={"fundo":"37,25", "caixa_id":str(caixas[0])}, follow_redirects=False)
    assert r.status_code == 303 and "?imprimir=abertura:" in r.headers["location"], r.headers
    with _admin() as adm:
        sid, ator, valor = adm.execute("""SELECT id,aberta_por,fundo_troco FROM fin_sessao_caixa
             WHERE caixa_id=%s AND company_id=%s AND estado='aberta'""", (caixas[0], cid)).fetchone()
        assert (ator, valor) == (uid, Decimal("37.25"))
        assert adm.execute("""SELECT tipo,valor,usuario_id FROM fin_movimento_caixa
             WHERE sessao_id=%s AND company_id=%s""",(sid,cid)).fetchall() == [("abertura", valor, uid)]
        mid, = adm.execute("""SELECT id FROM fin_movimento WHERE company_id=%s AND ref=%s
             AND tipo='lancamento' AND estado='lancado' AND valor_total=%s""",
                           (cid, f"auto:pdv_abertura:{sid}", valor)).fetchone()
        assert set(adm.execute("""SELECT conta_id,debito,credito FROM fin_movimento_linha
             WHERE movimento_id=%s AND company_id=%s""", (mid,cid)).fetchall()) == {
                 (contas[0], valor, Decimal(0)), (contas[1], Decimal(0), valor)}
        payload, = adm.execute("""SELECT payload FROM sync_outbox WHERE company_id=%s AND aggregate_id=%s
            AND aggregate_type='fin.movimento' ORDER BY aggregate_version DESC LIMIT 1""",(cid,mid)).fetchone()
        assert payload["estado"]=="lancado" and payload["ref"]==f"auto:pdv_abertura:{sid}"
        assert {(x["conta_id"], Decimal(str(x["debito"])), Decimal(str(x["credito"])))
                for x in payload["linha_ids"]} == {(str(contas[0]),valor,Decimal(0)), (str(contas[1]),Decimal(0),valor)}
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert not env.acesso.pode("fin.movimento", "create")
        assert not env.acesso.pode("fin.movimento", "read")
        with env.acesso.sistema(), pytest.raises(AccessError, match="Campo econômico"):
            L._existente(env, f"auto:pdv_abertura:{sid}")
        with pytest.raises(C.CaixaErro, match="já tem um caixa aberto"):
            C.abrir(env, caixas[0], "37.25", uid, token_terminal=token)
        with pytest.raises(AccessError):
            env["fin.sessao_caixa"].create({"caixa_id":caixas[1],"fundo_troco":37,"aberta_por":uid})
    depois = snapshot(cid)
    assert sequencia(cid)[0][1] == seq_antes[0][1]+1
    assert {k: depois[k]-antes[k] for k in antes if k!="sync_outbox"} == {
        "fin_sessao_caixa":1,"fin_movimento_caixa":1,"fin_movimento":1,"fin_movimento_linha":2,
        "fin_parcela":0,"fin_regra_contabil":0,"fin_diario":0}


@pytest.mark.parametrize("falha", ["sem_regra", "conta_igual", "sem_seq", "gancho_falhou", "partida_errada",
                                   "ator_falso", "terminal_vinculado", "regra_registro", "grupo_revogado"])
def test_abertura_falha_sem_efeitos_mesmo_com_commit(preparado, monkeypatch, falha):
    cid, uid, caixas, contas = preparado
    if falha in ("sem_regra","conta_igual"):
        with _admin() as adm:
            if falha == "sem_regra":
                adm.execute("UPDATE fin_regra_contabil SET ativo=false WHERE company_id=%s AND codigo='pdv_suprimento'",(cid,))
            else:
                adm.execute("UPDATE fin_regra_contabil SET conta_credito_id=%s WHERE company_id=%s AND codigo='pdv_suprimento'",
                            (contas[0],cid))
    elif falha == "sem_seq":
        with _admin() as adm:
            adm.execute("DELETE FROM settings_sequencia WHERE company_id=%s AND codigo='fin.movimento.lancamento'",(cid,))
    elif falha == "terminal_vinculado":
        with env_commit(cid) as env:
            terminal = T.registrar_terminal(env, "token-sintetico-"+uuid4().hex)
            T.vincular(env, terminal.id, caixas[0])
    elif falha in ("regra_registro", "grupo_revogado"):
        with _admin() as adm:
            gid = adm.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s",(uid,)).fetchone()[0]
            if falha == "grupo_revogado":
                adm.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s",(gid,))
            else:
                adm.execute("""INSERT INTO acesso_regra(id,nome,model,grupo_id,dominio,
                    perm_read,perm_write,perm_create,perm_unlink)
                    VALUES (%s,'QA só abertura zero','fin.sessao_caixa',%s,%s,false,false,true,false)""",
                    (uuid4(),gid,'[["fundo_troco","=",0]]'))
    elif falha == "gancho_falhou":
        def falhar(*args, **kwargs):
            raise ValueError("simulação de lançamento contábil recusado")
        monkeypatch.setattr(L,"lancar_regra",falhar)
    elif falha == "partida_errada":
        original = L.lancar_regra
        def errado(env,codigo,valor,chave,**kw):
            return original(env,codigo,valor+1,chave,**kw)
        monkeypatch.setattr(L,"lancar_regra",errado)
    antes = snapshot(cid)
    seq_antes = sequencia(cid)
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises((C.CaixaErro, AccessError)) as exc:
            C.abrir(env,caixas[0],"20",None if falha=="ator_falso" else uid)
        assert "validação contábil" in str(exc.value) or falha == "grupo_revogado"
    assert snapshot(cid) == antes
    assert sequencia(cid) == seq_antes


@pytest.mark.parametrize("vinculado", [False, True])
def test_duas_aberturas_concorrentes_uma_partida(preparado, vinculado):
    cid, uid, caixas, _ = preparado
    token = None
    if vinculado:
        token = T.novo_token()
        with env_commit(cid) as env:
            terminal = T.registrar_terminal(env, token)
            T.vincular(env, terminal.id, caixas[0])
    antes = snapshot(cid)
    barreira = Barrier(2)
    def abrir():
        with db.pooled_env(user_id=uid,company_id=cid,company_ids=[cid]) as env:
            barreira.wait(timeout=10)
            try:
                C.abrir(env,caixas[0],"12",uid,token_terminal=token)
                return True
            except C.CaixaErro as exc:
                assert "já tem um caixa aberto" in str(exc)
                return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: abrir(), range(2))) == [False, True]
    depois = snapshot(cid)
    assert depois["fin_sessao_caixa"]-antes["fin_sessao_caixa"] == 1
    assert depois["fin_movimento_caixa"]-antes["fin_movimento_caixa"] == 1
    assert depois["fin_movimento"]-antes["fin_movimento"] == 1
    assert depois["fin_movimento_linha"]-antes["fin_movimento_linha"] == 2


def test_outra_empresa_permitida_nao_autoriza_caixa_ou_conta(preparado, companies):
    from mooduo.orm import Environment

    cid, uid, caixas, _ = preparado
    outra = companies["B"]
    antes = snapshot(cid)
    class DescartarFixture(Exception):
        pass

    with pytest.raises(DescartarFixture):
        with db.pooled_env(user_id=None, company_id=outra, company_ids=[cid,outra]) as setup:
            # Dados de outra empresa apenas nesta transação de laboratório.
            setup.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)",(uid,outra))
            caixa = _caixa(setup, "outros")
            conta = setup["fin.conta"].create({
                "company_id": outra, "codigo":f"QA-{uuid4().hex[:10]}",
                "nome":"Caixa exclusivamente outra empresa","tipo":"asset_cash"})
            setup.conn.execute("""UPDATE fin_regra_contabil SET conta_credito_id=%s
                WHERE company_id=%s AND codigo='pdv_suprimento'""",(conta.id,cid))
            ator = Environment(setup.conn, user_id=uid, company_id=cid, company_ids=[cid,outra],
                              node_id=setup.node_id,node_tag=setup.node_tag)
            ator.apply_db_context()
            assert ator["fin.caixa"].browse([caixa.id])
            with pytest.raises(C.CaixaErro, match="Troque para a empresa"):
                C.abrir(ator,caixa.id,"10",uid)
            with pytest.raises(C.CaixaErro, match="validação contábil"):
                C.abrir(ator,caixas[0],"10",uid)
            assert not setup.conn.execute("SELECT 1 FROM fin_sessao_caixa WHERE caixa_id=ANY(%s)",
                                         ([caixa.id, caixas[0]],)).fetchone()
            raise DescartarFixture()
    assert snapshot(cid)==antes


@pytest.mark.parametrize("falha", ["ausente", "incorreto", "outro_caixa", "bloqueado", "pendente", "inativo", "desvinculado"])
def test_token_terminal_invalido_nao_confirma_abertura(preparado, falha):
    cid, uid, caixas, _ = preparado
    token = T.novo_token()
    with env_commit(cid) as env:
        terminal = T.registrar_terminal(env, token)
        T.vincular(env, terminal.id, caixas[0])
        if falha == "outro_caixa":
            outro_token = T.novo_token()
            outro = T.registrar_terminal(env, outro_token)
            T.vincular(env, outro.id, caixas[1])
            token = outro_token
        elif falha == "desvinculado":
            outro = T.registrar_terminal(env, token + "-novo")
            token += "-novo"
        elif falha in ("bloqueado", "pendente", "inativo"):
            # Estado divergente sintético: a FK ainda aponta ao dispositivo.
            vals = {"ativo":False} if falha == "inativo" else {"estado":falha}
            terminal.write(vals)
    if falha == "ausente":
        token = None
    elif falha == "incorreto":
        token = T.novo_token()
    antes, seq_antes = snapshot(cid), sequencia(cid)
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises(C.CaixaErro, match="validação contábil"):
            C.abrir(env, caixas[0], "12", uid, token_terminal=token)
    assert snapshot(cid) == antes and sequencia(cid) == seq_antes


def test_terminal_de_outra_empresa_nao_autoriza_caixa(preparado, companies):
    from mooduo.orm import Environment

    cid, uid, caixas, _ = preparado
    outra = companies["B"]
    antes, seq_antes = snapshot(cid), sequencia(cid)
    token = T.novo_token()

    class DescartarFixture(Exception):
        pass

    with pytest.raises(DescartarFixture):
        with db.pooled_env(user_id=None, company_id=outra, company_ids=[cid,outra]) as setup:
            setup.conn.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (uid,outra))
            terminal = T.registrar_terminal(setup, token)
            terminal.write({"estado":"ativo"})
            # Vínculo inválido simulado pela FK simples, não pela API nativa.
            setup.conn.execute("UPDATE fin_caixa SET terminal_id=%s WHERE id=%s AND company_id=%s",
                               (terminal.id,caixas[0],cid))
            ator = Environment(setup.conn,user_id=uid,company_id=cid,company_ids=[cid,outra],
                              node_id=setup.node_id,node_tag=setup.node_tag)
            ator.apply_db_context()
            assert ator["pos.terminal"].browse([terminal.id])
            with pytest.raises(C.CaixaErro,match="validação contábil"):
                C.abrir(ator,caixas[0],"10",uid,token_terminal=token)
            assert not setup.conn.execute("SELECT 1 FROM fin_sessao_caixa WHERE caixa_id=%s",
                                         (caixas[0],)).fetchone()
            raise DescartarFixture()
    assert snapshot(cid)==antes and sequencia(cid)==seq_antes
