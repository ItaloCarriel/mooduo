"""Turno operacional não deve expor nem operar títulos financeiros ainda em revisão."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.orm import AccessError
from mooduo.web.app import brl
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_caixa_controle import _caixa, _forma, _titulo


def test_caixa_proprio_preservado_sem_titulos_ou_bancos(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        caixa = _caixa(env, "recebimento")
        forma = _forma(env, "dinheiro", "Dinheiro")
        _fat, parcela, cli = _titulo(env, "543.21")
        s = C.abrir(env, caixa.id, "0", uid)
        caixa_id, sid, pid, fid, nome = caixa.id, s.id, parcela.id, forma.id, cli.nome
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
                    SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
                    ON CONFLICT DO NOTHING""", (uid,))
    url = f"/pdv/controle/sessao/{sid}"
    r = web_qa.get(url, follow_redirects=False)
    assert r.status_code == 200 and brl(Decimal("543.21")) in r.text and nome in r.text

    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    banco, ordem, rec = uuid4(), uuid4(), uuid4()
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.titulos_em_aberto(env, nome)
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.receber_titulo(env, sid, pid, fid, "10")
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.receber_ordem(env, ordem, uid)
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.receber_ordem(env, ordem, uid, lancar=True)
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.estornar_recebimento(env, rec, "motivo")
        with pytest.raises(AccessError, match="Recebimentos de títulos"):
            C.transferir(env, sid, "1", f"banco:{banco}", "motivo", uid)
        assert all(d["valor"].startswith("caixa:") for d in C.destinos_de_transferencia(env, sid))

    def nunca(*args, **kwargs):
        pytest.fail("O turno no lab não pode consultar títulos ou OS.")

    with monkeypatch.context() as mp:
        mp.setattr(C, "titulos_em_aberto", nunca)
        mp.setattr(C, "receber_ordem", nunca)
        for uri in (url, url + f"?os={ordem}", url + "?q=543"):
            r = web_qa.get(uri, follow_redirects=False)
            assert r.status_code == 200
            assert nome not in r.text and brl(Decimal("543.21")) not in r.text
            assert "Recebimentos de títulos e operações bancárias em revisão" in r.text
            assert f'{url}/fechar' in r.text and f'{url}/sangria' in r.text
            assert 'name="parcela_id"' not in r.text and 'value="banco:' not in r.text

    for method, uri, data in (
        ("POST", url + "/receber", {"parcela_id": str(pid), "forma_id": str(fid), "valor": "10"}),
        ("GET", f"/pdv/controle/os/{ordem}", {}),
        ("POST", f"/pdv/controle/os/{ordem}/lancar", {}),
        ("POST", url + f"/estornar/{rec}", {"motivo": "teste"}),
        ("POST", url + "/transferir", {"valor": "1", "destino": f"banco:{banco}", "motivo": "teste"}),
    ):
        r = web_qa.request(method, uri, data=data if method == "POST" else None, follow_redirects=False)
        assert r.status_code == 303, (uri, r.status_code)
        painel = web_qa.get("/pdv/controle", follow_redirects=False)
        assert C.MENSAGEM_FINANCEIRO_LAB in painel.text
    with _admin() as adm:
        assert adm.execute("SELECT saldo FROM fin_parcela WHERE id=%s", (pid,)).fetchone()[0] == Decimal("543.21")
        assert adm.execute("SELECT count(*) FROM fin_movimento_caixa WHERE sessao_id=%s AND tipo<>'abertura'", (sid,)).fetchone()[0] == 0

    # Consulta e fechamento de turno próprio sem tocar na parte financeira.
    assert web_qa.get(url + "/relatorio", follow_redirects=False).status_code == 200
    assert web_qa.get(url + "/fechar", follow_redirects=False).status_code == 200
    r = web_qa.post(url + "/fechar", data={f"contado_{fid}": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/relatorio" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT estado FROM fin_sessao_caixa WHERE id=%s", (sid,)).fetchone()[0] == "fechada"
    r = web_qa.post(f"/pdv/controle/{caixa_id}/abrir", data={"fundo": "0"}, follow_redirects=False)
    assert r.status_code == 303 and "/sessao/" in r.headers["location"]
    with _admin() as adm:
        assert adm.execute("SELECT count(*) FROM fin_sessao_caixa WHERE caixa_id=%s AND estado='aberta' AND aberta_por=%s",
                           (caixa_id, uid)).fetchone()[0] == 1
