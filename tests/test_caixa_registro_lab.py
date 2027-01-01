"""Ações genéricas não pulam a fronteira do caixa em revisão."""
from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.orm import AccessError
from mooduo.orm.safe_api import names_for
from mooduo.orm.safe_eval import SandboxError, safe_exec
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma


def test_caixa_registro_nativo_sem_escrita_generica(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        forma = _forma(env, "dinheiro", "Dinheiro")
        novo = _caixa(env, "outros")
        s = C.abrir(env, _caixa(env, "outros").id, "100")
        fechado = C.abrir(env, _caixa(env, "outros").id, "0")
        C.fechar_sessao(env, fechado.id, {forma.id: "0"})
        fid, novo_id, sid, fechado_id = forma.id, novo.id, s.id, fechado.id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
            ON CONFLICT DO NOTHING""", (uid,))
        mid = adm.execute("SELECT id FROM fin_movimento_caixa WHERE sessao_id=%s", (sid,)).fetchone()[0]
        conf_id = adm.execute("SELECT id FROM fin_sessao_forma WHERE sessao_id=%s", (fechado_id,)).fetchone()[0]
        antes = adm.execute("SELECT count(*) FROM fin_movimento WHERE company_id=%s", (cid,)).fetchone()[0]
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        sessao, mov, conf = (env[modelo].browse([rid]) for modelo, rid in
                             (("fin.sessao_caixa", sid), ("fin.movimento_caixa", mid),
                              ("fin.sessao_forma", conf_id)))
        abertura = {"caixa_id": novo_id, "fundo_troco": 20, "aberta_por": uid}
        movimento = {"sessao_id": sid, "tipo": "suprimento", "valor": 30, "forma_id": fid,
                     "usuario_id": uid, "motivo": "Reforço de caixa"}
        contagem = {"sessao_id": sid, "forma_id": fid, "valor_sistema": 0, "valor_contado": 50}
        for acao in (
            lambda: env["fin.sessao_caixa"].create(abertura),
            lambda: env["fin.sessao_caixa"].create_batch([{**abertura, "fundo_troco": 0}, abertura]),
            lambda: sessao.write({"fundo_troco": 33}),
            lambda: sessao.write({"estado": "fechada", "fechada_por": uid}),
            lambda: sessao.write({"forma_ids": [contagem]}),
            lambda: env["fin.movimento_caixa"].create(movimento),
            lambda: env["fin.movimento_caixa"].create({**movimento, "tipo": "venda"}),
            lambda: mov.write({"valor": 1}),
            lambda: env["fin.sessao_forma"].create(contagem),
            lambda: conf.write({"valor_contado": 5}),
            lambda: conf.unlink(),
        ):
            with pytest.raises(AccessError, match="fluxo de abertura ou fechamento"):
                acao()
        # O interpretador verdadeiro do Studio também chega ao ORM com o ator,
        # não consegue obter a autorização interna de uma gravação nativa.
        nomes = names_for(env, sessao, writable=True)
        for code, vals in (
            ("env['fin.sessao_caixa'].create(v)", abertura),
            ("record.write(v)", {"estado": "fechada"}),
            ("env['fin.movimento_caixa'].create(v)", movimento),
            ("env['fin.sessao_forma'].create(v)", contagem),
        ):
            with pytest.raises(SandboxError, match="fluxo de abertura ou fechamento"):
                safe_exec(code, {**nomes, "v": vals})
        # Nem o modo de sistema de um gancho genérico é autorização de caixa.
        with env.acesso.sistema(), pytest.raises(AccessError, match="fluxo de abertura ou fechamento"):
            env["fin.sessao_caixa"].create(abertura)
    assert web_qa.get(f"/pdv/controle/sessao/{sid}/relatorio").status_code == 200
    r = web_qa.post(f"/pdv/controle/{novo_id}/abrir", data={"fundo": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/sessao/" in r.headers["location"]
    with _admin() as adm:
        novo_sid = adm.execute("SELECT id FROM fin_sessao_caixa WHERE caixa_id=%s", (novo_id,)).fetchone()[0]
    # Falha tardia no log não pode deixar fechamento parcial, mesmo quando
    # um chamador de serviço captura a exceção e confirma a transação externa.
    def falhar_log(*args, **kwargs):
        raise C.CaixaErro("falha sintética no histórico")

    with monkeypatch.context() as mp:
        mp.setattr(C, "_log", falhar_log)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
            with pytest.raises(C.CaixaErro, match="falha sintética"):
                C.fechar_sessao(env, novo_sid, {fid: "0"}, uid)
            assert env["fin.sessao_caixa"].browse([novo_sid]).estado == "aberta"
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM fin_sessao_forma WHERE sessao_id=%s",
                           (novo_sid,)).fetchone()[0] == 0
        assert adm.execute("SELECT tipo FROM fin_movimento_caixa WHERE sessao_id=%s",
                           (novo_sid,)).fetchall() == [("abertura",)]
    r = web_qa.post(f"/pdv/controle/sessao/{novo_sid}/fechar", data={f"contado_{fid}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado,fundo_troco FROM fin_sessao_caixa WHERE id=%s",
                           (sid,)).fetchone() == ("aberta", Decimal("100"))
        assert adm.execute("SELECT tipo,valor FROM fin_movimento_caixa WHERE sessao_id=%s",
                           (sid,)).fetchall() == [("abertura", Decimal("100"))]
        assert adm.execute("SELECT count(*) FROM fin_sessao_forma WHERE sessao_id=%s",
                           (sid,)).fetchone()[0] == 0
        assert adm.execute("SELECT valor_contado FROM fin_sessao_forma WHERE id=%s",
                           (conf_id,)).fetchone() == (Decimal("0"),)
        assert adm.execute("SELECT count(*) FROM fin_movimento WHERE company_id=%s",
                           (cid,)).fetchone()[0] == antes
        assert adm.execute("SELECT estado,fundo_troco FROM fin_sessao_caixa WHERE id=%s",
                           (novo_sid,)).fetchone() == ("fechada", Decimal("0"))
        assert adm.execute("SELECT tipo,valor FROM fin_movimento_caixa WHERE sessao_id=%s ORDER BY tipo",
                           (novo_sid,)).fetchall() == [("abertura", Decimal("0")), ("fechamento", Decimal("0"))]
