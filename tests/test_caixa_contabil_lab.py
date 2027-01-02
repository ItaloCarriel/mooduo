"""Caixa operacional não confirma valores sem fronteira contábil autorizada."""
from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.addons.mooduo_pos_base import terminal as T
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma


def test_caixa_nao_confirma_valores_sem_lancamento(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        forma = _forma(env, "dinheiro", "Dinheiro")
        novo = _caixa(env, "outros")
        origem = _caixa(env, "outros")
        destino = _caixa(env, "outros")
        s = C.abrir(env, origem.id, "100")
        d = C.abrir(env, destino.id, "0")
        fid, novo_id, sid, did, destino_id = forma.id, novo.id, s.id, d.id, destino.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
                       SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
                       ON CONFLICT DO NOTHING""", (uid,))
        adm.execute("UPDATE fin_regra_contabil SET ativo=false WHERE company_id=%s AND codigo='pdv_suprimento'",
                    (cid,))
        antes = adm.execute("SELECT count(*) FROM fin_movimento WHERE company_id=%s", (cid,)).fetchone()[0]
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    base = f"/pdv/controle/sessao/{sid}"
    vazio = f"/pdv/controle/sessao/{did}"
    for path, data in (
        (f"/pdv/controle/{novo_id}/abrir", {"fundo": "20"}),
        (base + "/suprimento", {"valor": "30", "motivo": "Reforço de caixa"}),
        (base + "/sangria", {"valor": "10", "motivo": "Retirada do caixa"}),
        (base + "/transferir", {"valor": "5", "destino": f"caixa:{destino_id}", "motivo": "Transferência de caixa"}),
        (base + "/fechar", {f"contado_{fid}": "90"}),
        (base + "/fechar", {f"contado_{fid}": "0"}),
        (vazio + "/fechar", {f"contado_{fid}": "1"}),
    ):
        r = web_qa.post(path, data=data, follow_redirects=False)
        assert r.status_code == 303 and "imprimir=" not in r.headers["location"], path
        assert C.MENSAGEM_CONTABIL_CAIXA_LAB in web_qa.get(r.headers["location"]).text
    # Chamadas de serviço sem depender do redirect/rollback da camada HTTP.
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        for acao in (
            lambda: C.abrir(env, novo_id, "20", uid),
            lambda: C.suprimento(env, sid, "30", "Reforço de caixa", uid),
            lambda: C.sangria(env, sid, "10", "Retirada de caixa", uid),
            lambda: C.transferir(env, sid, "5", f"caixa:{destino_id}", "Transferência", uid),
            lambda: C.fechar_sessao(env, sid, {}, uid),
            lambda: C.fechar_sessao(env, did, {fid: "1"}, uid),
        ):
            with pytest.raises(C.CaixaErro, match="validação contábil"):
                acao()
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
                       SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Administrador'
                       ON CONFLICT DO NOTHING""", (uid,))
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert T.pode_gerenciar_caixas(env)
        with pytest.raises(C.CaixaErro, match="validação contábil"):
            T.fechar_de_outro_computador(env, sid, {fid: "90"}, "Computador perdido", uid)
    r = web_qa.post(base + "/fechar", data={"remoto": "1", "justificativa": "Computador perdido",
                                         f"contado_{fid}": "90"}, follow_redirects=False)
    assert r.status_code == 303 and "imprimir=" not in r.headers["location"]
    assert C.MENSAGEM_CONTABIL_CAIXA_LAB in web_qa.get(r.headers["location"]).text
    with _admin() as adm:
        a = adm.execute("SELECT id,fundo_troco FROM fin_sessao_caixa WHERE caixa_id=%s", (novo_id,)).fetchall()
        b = adm.execute("SELECT id,tipo,valor FROM fin_movimento_caixa WHERE sessao_id=ANY(%s) AND tipo<>'abertura'",
                        ([sid, did],)).fetchall()
        c = adm.execute("SELECT id,valor_contado,valor_sistema FROM fin_sessao_forma WHERE sessao_id=ANY(%s)",
                        ([sid, did],)).fetchall()
        refs = [f"auto:pdv_abertura:{row[0]}" for row in a]
        refs += [f"auto:pdv_{row[1]}:{row[0]}" for row in b if row[1] in ("suprimento", "sangria")]
        refs += [f"auto:{regra}:{row[0]}" for row in c for regra in
                 ("pdv_quebra_falta", "pdv_quebra_sobra", "pdv_recolhimento_fechamento")]
        postings = adm.execute("SELECT ref,estado FROM fin_movimento WHERE company_id=%s AND ref=ANY(%s)",
                               (cid, refs)).fetchall()
        assert not a and not b and not c and not postings
        assert adm.execute("SELECT count(*) FROM fin_movimento WHERE company_id=%s", (cid,)).fetchone()[0] == antes
        assert adm.execute("SELECT estado,fundo_troco FROM fin_sessao_caixa WHERE id=%s", (sid,)).fetchone() == (
            "aberta", Decimal("100"))
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=ANY(%s)", ([sid, did],)).fetchone()[0] == 0
    # Continuam disponíveis relatório/conferência e operações sem valor.
    assert web_qa.get(base + "/relatorio").status_code == 200
    assert web_qa.get(base + "/fechar").status_code == 200
    r = web_qa.post(vazio + "/fechar", data={f"contado_{fid}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    r = web_qa.post(f"/pdv/controle/{novo_id}/abrir", data={"fundo": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/sessao/" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (did,)).fetchone()[0] == "fechada"
        assert adm.execute("SELECT fundo_troco FROM fin_sessao_caixa WHERE caixa_id=%s", (novo_id,)
                           ).fetchone()[0] == Decimal("0")
