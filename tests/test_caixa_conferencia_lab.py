"""Conferência operacional deve validar formas e histórico antes de fechar."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.addons.mooduo_pos_base import terminal as T
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa
from tests.test_caixa_escopo_lab import lojas_extras  # noqa: F401


def test_conferencia_multiloja_e_historico_remoto(web_qa, lojas_extras, monkeypatch):
    a, uid = web_qa.empresa.id, web_qa.empresa.user_id
    b, c = lojas_extras
    with env_commit(a) as env:
        fa = env["pgto.forma"].create({"nome": "01 QA A dinheiro", "tipo": "dinheiro"}).id
        sessao = C.abrir(env, _caixa(env, "outros").id, "0").id
        fundo = C.abrir(env, _caixa(env, "outros").id, "15").id
        inativa = env["pgto.forma"].create({"nome": "QA inativa", "tipo": "pix", "ativo": False}).id
        crediario = env["pgto.forma"].create({"nome": "QA crediário", "tipo": "crediario"}).id
    with env_commit(b) as env:
        fb = env["pgto.forma"].create({"nome": "00 QA B dinheiro", "tipo": "dinheiro"}).id
        fundo_b = C.abrir(env, _caixa(env, "outros").id, "12").id
    with env_commit(c) as env:
        fc = env["pgto.forma"].create({"nome": "QA C dinheiro", "tipo": "dinheiro"}).id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Administrador'
            ON CONFLICT DO NOTHING""", (uid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    web_qa.post("/empresa", data={"company_id": str(a), "modo": "todas"}, follow_redirects=False)
    # B visível, mas nenhuma forma de B deve determinar a conferência de A.
    with db.pooled_env(user_id=uid, company_id=a, company_ids=[a, b]) as env:
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([fundo])) == {fa: Decimal("15")}
        assert C.sistema_por_forma(env, env["fin.sessao_caixa"].browse([fundo_b])) == {fb: Decimal("12")}
        for fid in (fb, fc, uuid4(), None, inativa, crediario):
            with pytest.raises(C.CaixaErro, match="Forma de pagamento"):
                T.fechar_de_outro_computador(env, sessao, {fid: "0"}, "Computador perdido", uid)
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s", (sessao,)).fetchone()[0] == 0
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (sessao,)).fetchone()[0] == "aberta"
    url = f"/pdv/controle/sessao/{sessao}/fechar"
    for fid in (fb, fc, uuid4(), inativa, crediario):
        r = web_qa.post(url, data={"remoto": "1", "justificativa": "Computador perdido",
                                    f"contado_{fid}": "0"}, follow_redirects=False)
        assert r.status_code == 303 and "/relatorio" not in r.headers["location"]
        assert "Forma de pagamento" in web_qa.get(r.headers["location"]).text

    def falhar(*args, **kwargs):
        raise C.CaixaErro("falha sintética tardia")

    with monkeypatch.context() as mp:
        mp.setattr(C, "_log", falhar)
        with db.pooled_env(user_id=uid, company_id=a, company_ids=[a, b]) as env:
            with pytest.raises(C.CaixaErro, match="falha sintética"):
                T.fechar_de_outro_computador(env, sessao, {fa: "0"}, "Computador perdido", uid)
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s", (sessao,)).fetchone()[0] == 0
        assert adm.execute("SELECT count(*) FROM fin_sessao_forma WHERE sessao_id=%s", (sessao,)).fetchone()[0] == 0
    r = web_qa.post(url, data={"remoto": "1", "justificativa": "Computador perdido",
                                f"contado_{fa}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (sessao,)).fetchone()[0] == "fechada"
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s AND tipo='computador'",
                           (sessao,)).fetchone()[0] == 1


def test_conferencia_nao_fecha_com_historico_truncado(web_qa, monkeypatch):
    a, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(a) as env:
        fid = env["pgto.forma"].create({"nome": "QA dinheiro", "tipo": "dinheiro"}).id
        sid = C.abrir(env, _caixa(env, "outros").id, "0").id
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
            ON CONFLICT DO NOTHING""", (uid,))
        # Um movimento antigo positivo seguido por 20 mil registros monetários
        # compensados, sintéticos. O corte atual omite o saldo de R$1.
        adm.execute("""INSERT INTO fin_movimento_caixa(id,company_id,sessao_id,tipo,forma_id,valor,hlc,criado_em)
            VALUES(gen_random_uuid(),%s,%s,'venda',%s,1,'qa','2023-01-01')""", (a, sid, fid))
        adm.execute("""INSERT INTO fin_movimento_caixa(id,company_id,sessao_id,tipo,forma_id,valor,hlc,criado_em)
            SELECT gen_random_uuid(),%s,%s,CASE WHEN n%%2=0 THEN 'venda' ELSE 'estorno' END,%s,
                   1,'qa','2024-01-01'::timestamptz + n*interval '1 second'
              FROM generate_series(1,20000) n""", (a, sid, fid))
        # Garante que a abertura zero não ocupa o limite dos 20 mil mais recentes.
        adm.execute("UPDATE fin_movimento_caixa SET criado_em='2022-01-01' WHERE sessao_id=%s AND tipo='abertura'", (sid,))
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=a, company_ids=[a]) as env:
        with pytest.raises(C.CaixaErro, match="histórico completo"):
            C.fechar_sessao(env, sid, {fid: "0"}, uid)
    with _admin() as adm:
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (sid,)).fetchone()[0] == "aberta"
        assert adm.execute("SELECT count(*) FROM pos_log WHERE sessao_id=%s", (sid,)).fetchone()[0] == 0
