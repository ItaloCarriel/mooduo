"""Fronteira HTTP de DF-e recebidos: dados e sessões exclusivamente sintéticos."""
from uuid import uuid4

import pytest

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_dfe_rotas_recusadas_antes_de_xml_pdf_ou_sefaz(web_qa, monkeypatch):
    from mooduo.web import dfe_web as W

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    assert web_qa.get("/dfe", follow_redirects=False).status_code == 200
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca(*args, **kwargs):
        pytest.fail("DF-e em revisão não pode consultar ou emitir documentos fiscais.")

    monkeypatch.setattr(W.S, "executar", nunca)
    monkeypatch.setattr(W.S, "pdf_do_documento", nunca)
    monkeypatch.setattr(W, "_manifestar_um", nunca)
    monkeypatch.setattr(W.leitura, "ler", nunca)
    monkeypatch.setattr(W.leitura, "ler_resumo", nunca)
    rid = str(uuid4())
    urls = {(m, r.path.format(rid=rid)) for r in W.router.routes for m in r.methods}
    assert urls == {
        ("GET", "/dfe"), ("POST", "/dfe/buscar"),
        ("GET", f"/dfe/{rid}"), ("POST", f"/dfe/{rid}/manifestar"),
        ("GET", f"/dfe/{rid}/pdf"), ("GET", f"/dfe/{rid}/xml"),
    }
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for metodo, url in sorted(urls):
                r = web_qa.request(metodo, url, follow_redirects=False)
                assert r.status_code == 403, r.text[:500]
                assert r.headers["Cache-Control"] == "private, no-store"
                assert W.MENSAGEM_REVISAO_DFE in r.text
            for params in ({"aba": "erros"}, {"aba": "cte", "g": "valor"},
                           {"s": "valor:10000", "c": "xml|contem|QA"}):
                r = web_qa.get("/dfe", params=params, follow_redirects=False)
                assert r.status_code == 403
                assert r.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
