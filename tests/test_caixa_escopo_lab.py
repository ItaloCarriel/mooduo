"""Escopo de loja ativa nas operações do controle de caixa, com visão multiempresa."""
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.addons.mooduo_pos_base import terminal as T
from mooduo.seed import cnpj_com_dv
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma


@pytest.fixture()
def lojas_extras(empresa_isolada):
    b, c = uuid4(), uuid4()
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
                       SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
                       ON CONFLICT DO NOTHING""", (empresa_isolada.user_id,))
        for cid in (b, c):
            adm.execute("""INSERT INTO core_company
                            (id,group_id,cnpj,razao_social,nome_fantasia,segmento,uf,municipio_ibge,regime_tributario)
                           SELECT %s,group_id,%s,'QA Loja extra','QA Loja extra','servicos','AM','1302603','simples'
                           FROM core_company WHERE id=%s""",
                        (cid, cnpj_com_dv(f"9{uuid4().int % 10**11:011d}"), empresa_isolada.id))
            adm.execute("INSERT INTO sync_node_company(node_id,company_id) SELECT id,%s FROM core_node LIMIT 1", (cid,))
        adm.execute("INSERT INTO core_user_company(user_id,company_id) VALUES(%s,%s)", (empresa_isolada.user_id, b))
    try:
        yield b, c
    finally:
        with _admin() as adm:
            adm.execute("SET session_replication_role=replica")
            for (t,) in adm.execute("""SELECT table_name FROM information_schema.columns
                       WHERE column_name='company_id' AND table_schema='public' AND table_name<>'core_company'"""):
                adm.execute(f'DELETE FROM "{t}" WHERE company_id=ANY(%s)', ([b, c],))
            adm.execute("DELETE FROM core_company WHERE id=ANY(%s)", ([b, c],))
            adm.execute("SET session_replication_role=origin")


def test_loja_ativa_e_terminal_preservam_visao_multiloja_e_caixa_compartilhado(web_qa, lojas_extras, monkeypatch):
    a, uid = web_qa.empresa.id, web_qa.empresa.user_id
    b, c = lojas_extras

    def montar(cid, vinculado=False):
        with env_commit(cid) as env:
            forma = _forma(env, "dinheiro", "Dinheiro")
            caixa = _caixa(env, "outros")
            token = None
            if vinculado:
                token = T.novo_token()
                term = T.registrar_terminal(env, token)
                T.vincular(env, term.id, caixa.id)
            # Abertura feita por outro operador: o turno pertence ao terminal.
            s = C.abrir(env, caixa.id, "10" if cid == a else "0")
            return caixa.id, s.id, forma.id, token

    _ca, sa, _fa, _ = montar(a)
    cb, sb, fb, token = montar(b, True)
    _cb2, sb2, _fb2, _token2 = montar(b, True)
    _cc, sc, _fc, _ = montar(c)
    r = web_qa.post("/empresa", data={"company_id": str(a), "modo": "todas"}, follow_redirects=False)
    assert r.status_code == 303
    base = "/pdv/controle/sessao/"
    ua, ub, uc = (base + str(s) for s in (sa, sb, sc))
    # No legado a empresa ativa sem terminal vinculado permitia abrir o turno
    # operacional de B, mesmo com o terminal de B vinculado.
    assert web_qa.get(ub, follow_redirects=False).status_code == 200
    assert web_qa.get(ub + "/fechar", follow_redirects=False).status_code == 200

    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    msg = "Troque para a empresa deste caixa"
    assert web_qa.get(ua, follow_redirects=False).status_code == 200
    assert web_qa.get(ub + "/relatorio", follow_redirects=False).status_code == 200
    assert web_qa.get(uc + "/relatorio", follow_redirects=False).status_code == 303
    assert web_qa.get(uc, follow_redirects=False).status_code == 303
    assert web_qa.post("/empresa", data={"company_id": str(c)}, follow_redirects=False).status_code == 403

    for path in (ub, ub + "/fechar", ub + "/fechar?remoto=1"):
        assert web_qa.get(path, follow_redirects=False).status_code == 303
        assert msg in web_qa.get("/pdv/controle", follow_redirects=False).text

    for path, data in (
        (ub + "/suprimento", {"valor": "7", "motivo": "Teste QA"}),
        (ub + "/sangria", {"valor": "1", "motivo": "Teste QA"}),
        (ua + "/transferir", {"valor": "1", "destino": f"caixa:{cb}", "motivo": "Teste QA"}),
        (ub + "/fechar", {f"contado_{fb}": "0"}),
    ):
        assert web_qa.post(path, data=data, follow_redirects=False).status_code == 303
        assert msg in web_qa.get("/pdv/controle", follow_redirects=False).text

    # Serviços chamados fora da tela também devem falhar ANTES dos efeitos.
    with db.pooled_env(user_id=uid, company_id=a, company_ids=[a, b]) as env:
        assert C.destinos_de_transferencia(env, sa) == []
        for acao in (
            lambda: C.abrir(env, cb, "0", uid),
            lambda: C.suprimento(env, sb, "7", "Teste QA", uid),
            lambda: C.transferir(env, sa, "1", f"caixa:{cb}", "Teste QA", uid),
            lambda: C.fechar_sessao(env, sb, {fb: "0"}, uid),
        ):
            with pytest.raises(C.CaixaErro, match=msg):
                acao()

    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM fin_movimento_caixa WHERE sessao_id=ANY(%s) AND tipo<>'abertura'",
                           ([sa, sb, sc],)).fetchone()[0] == 0
        assert adm.execute("SELECT count(*) FROM fin_sessao_caixa WHERE id=ANY(%s) AND estado='aberta'",
                           ([sa, sb, sc],)).fetchone()[0] == 3
        assert adm.execute("SELECT count(*) FROM fin_sessao_forma WHERE sessao_id=ANY(%s)", ([sa, sb, sc],)
                           ).fetchone()[0] == 0

    # B ativa: o operador sem cookie não opera o terminal, mas o mesmo
    # operador com o cookie correto pode fechar um turno aberto por outro.
    web_qa.post("/empresa", data={"company_id": str(b), "modo": "todas"}, follow_redirects=False)
    assert web_qa.get(ub, follow_redirects=False).status_code == 303
    assert "computador ainda não está registrado" in web_qa.get("/pdv/controle", follow_redirects=False).text
    assert web_qa.get(ub + "/fechar?remoto=1", follow_redirects=False).status_code == 303
    assert "gerente do PDV" in web_qa.get("/pdv/controle", follow_redirects=False).text
    web_qa.cookies.set(T.COOKIE, token)
    assert web_qa.get(ub, follow_redirects=False).status_code == 200
    r = web_qa.post(ub + "/fechar", data={f"contado_{fb}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado,fechada_por FROM fin_sessao_caixa WHERE id=%s", (sb,)
                           ).fetchone() == ("fechada", uid)
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
                       SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Administrador'
                       ON CONFLICT DO NOTHING""", (uid,))

    # Gerente de PDV: remoto legítimo na empresa ativa, mas não em outra loja.
    web_qa.post("/empresa", data={"company_id": str(a), "modo": "todas"}, follow_redirects=False)
    with db.pooled_env(user_id=uid, company_id=a, company_ids=[a, b]) as env:
        assert T.pode_gerenciar_caixas(env)
        with pytest.raises(C.CaixaErro, match=msg):
            T.fechar_de_outro_computador(env, sb2, {}, "Computador perdido", uid)
    ub2 = base + str(sb2)
    assert web_qa.get(ub2 + "/fechar?remoto=1", follow_redirects=False).status_code == 303
    r = web_qa.post(ub2 + "/fechar", data={"remoto": "1", "justificativa": "Computador perdido",
                                        f"contado_{fb}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" not in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s AND tipo='computador'", (sb2,)
                           ).fetchone()[0] == 0
    web_qa.post("/empresa", data={"company_id": str(b), "modo": "todas"}, follow_redirects=False)
    assert web_qa.get(ub2 + "/fechar?remoto=1", follow_redirects=False).status_code == 200
    r = web_qa.post(ub2 + "/fechar", data={"remoto": "1", "justificativa": "Computador perdido",
                                        f"contado_{fb}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (sb2,)).fetchone()[0] == "fechada"
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s AND tipo='computador'", (sb2,)
                           ).fetchone()[0] == 1
