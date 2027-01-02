"""Uma venda recusada pela proteção do caixa não pode deixar efeitos parciais."""
from uuid import UUID

import pytest

from mooduo import db
from mooduo.addons.mooduo_pos_retail import servico as S
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_pdv_fluxo import _estoque, _forma, _loja, _produto
from tests.test_pdv_offline import _payload


@pytest.fixture()
def loja(web_qa):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        forma = _forma(env, "dinheiro", "Dinheiro")
        produto = _produto(env)
        caixa, sessao, ponto = _loja(env)
        _estoque(env, produto, ponto, 10)
        S._seq.obter(env, "pos.venda")
        dados = _payload(caixa, sessao, produto, forma, qtd="1", valor="10.00")
    with _admin() as adm:
        adm.execute("""INSERT INTO acesso_usuario_grupo(user_id,grupo_id)
            SELECT %s,id FROM acesso_grupo WHERE categoria='pdv' AND nome='Usuário'
            ON CONFLICT DO NOTHING""", (uid,))
    dados["usuario_id"] = str(uid)
    return dados


def _snapshot(cid):
    with _admin() as adm:
        tabelas = ("pos_venda", "pos_venda_item", "pos_pagamento",
                   "fin_movimento_caixa", "fin_movimento", "estoque_movimento", "core_parceiro")
        return {**{t: adm.execute(f"SELECT count(*) FROM {t} WHERE company_id=%s", (cid,)).fetchone()[0]
                   for t in tabelas},
                "sequencia": adm.execute("""SELECT proximo,periodo_atual FROM settings_sequencia
                    WHERE company_id=%s AND codigo='pos.venda'""", (cid,)).fetchone()}


def test_offline_http_sem_efeitos_parciais(web_qa, loja, monkeypatch):
    cid = web_qa.empresa.id
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    fiscal = []
    from mooduo.web import pdv_web
    monkeypatch.setattr(pdv_web, "_nfce_da_venda_offline", lambda *a: fiscal.append(a))
    res = web_qa.post("/pdv/api/sincronizar", json={"vendas": [loja]})
    assert res.status_code == 200, res.text
    item = res.json()["resultados"][0]
    assert item["uuid"] == loja["uuid"]
    assert item["ok"] is False and item["tentar_depois"] is False
    assert "Preserve a venda local" in item["erro"]
    assert not fiscal
    assert _snapshot(cid) == antes


def test_offline_servico_recusado_nao_grava_parcial(web_qa, loja, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        with pytest.raises(ValueError, match="Preserve a venda local"):
            S.sincronizar_venda(env, loja)
    assert _snapshot(cid) == antes


def test_finalizar_servico_recusado_nao_grava_parcial(web_qa, loja, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        venda = S.venda_do_caixa(env, UUID(loja["caixa_id"]), uid)
        S.incluir_item(env, venda.id, UUID(loja["itens"][0]["produto_id"]), 1)
        vid = venda.id
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        pagamentos = [{**p, "forma_id": UUID(p["forma_id"])} for p in loja["pagamentos"]]
        with pytest.raises(ValueError, match="Mantenha a venda em andamento"):
            S.finalizar(env, vid, pagamentos)
    assert _snapshot(cid) == antes
    with _admin() as adm:
        assert adm.execute("SELECT estado,cliente_id,numero FROM pos_venda WHERE id=%s",
                           (vid,)).fetchone() == ("rascunho", None, None)
    r = web_qa.post("/pdv/caixa/" + loja["caixa_id"] + "/finalizar",
                    data={"venda_id": str(vid), "forma_1": loja["pagamentos"][0]["forma_id"],
                          "valor_1": "10.00"}, follow_redirects=False)
    assert r.status_code == 303 and "/cupom" not in r.headers["location"]
    assert _snapshot(cid) == antes


def test_offline_reenvio_distingue_pagamento_confirmado_de_registro_parcial(web_qa, loja, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    with env_commit(cid) as env:
        confirmado = S.sincronizar_venda(env, loja)
        parcial = {**loja, "uuid": str(UUID(int=42))}
        env["pos.venda"].create({"caixa_id": UUID(loja["caixa_id"]),
                                "sessao_id": UUID(loja["sessao_id"]),
                                "usuario_id": uid, "estado": "suspensa",
                                "uuid_local": UUID(parcial["uuid"])})
    antes = _snapshot(cid)
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    res = web_qa.post("/pdv/api/sincronizar", json={"vendas": [loja, parcial]})
    assert res.status_code == 200, res.text
    ok, erro = res.json()["resultados"]
    assert ok["ok"] is True and ok["duplicada"] is True and ok["numero"] == confirmado["numero"]
    assert erro["ok"] is False and not erro["tentar_depois"] and "sem confirmação" in erro["erro"]
    assert _snapshot(cid) == antes
