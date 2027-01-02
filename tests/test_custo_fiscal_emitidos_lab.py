"""Rotas fiscais em revisão: testar rejeições, nunca chamar SEFAZ ou ADN."""
from uuid import uuid4

import pytest

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_fiscal_emitidos_lab as C
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_fiscal_emitidos_recusa_rotas_antes_de_servicos(web_qa, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento, nfse_distribuicao, pendentes, prontidao, servico
    from mooduo.web import fiscal_nfse_web as N, fiscal_web as W, nfse_portal_web as P

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    assert web_qa.get("/fiscal", follow_redirects=False).status_code == 200
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)

    def nunca(*args, **kwargs):
        pytest.fail("Rota fiscal em revisão não pode consultar, transmitir ou gerar documentos.")

    for mod, nomes in (
        (pendentes, ("listar", "transmitir", "configurar_automatico")),
        (faturamento, ("emitir_fatura", "montar_nota_da_fatura")),
        (nfse_distribuicao, ("importar", "candidatas", "vincular")),
        (prontidao, ("prontidao_nfse", "ligar_automatica")),
        (servico, ("cancelar_documento",)),
        (W.impressao, ("gerar", "gerar_formato")),
        (W, ("_montar_ou_erro", "_historico")),
        (N, ("_doc_para_cancelar",)),
        (P, ("_linhas",)),
    ):
        for nome in nomes:
            monkeypatch.setattr(mod, nome, nunca)

    rid = str(uuid4())
    urls = {(m, r.path.format(rid=rid))
            for mod in (W, N, P) for r in mod.router.routes for m in r.methods}
    assert len(urls) == 19
    assert ("GET", f"/fiscal/{rid}/xml") in urls
    assert ("GET", f"/fiscal/{rid}/danfe") in urls
    assert ("POST", f"/fiscal/fatura/{rid}/emitir") in urls
    assert ("POST", f"/fiscal/nfse-portal/{rid}/vincular") in urls
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for metodo, url in sorted(urls):
                kw = {"data": {"fatura_id": rid}} if metodo == "POST" else {}
                r = web_qa.request(metodo, url, follow_redirects=False, **kw)
                assert r.status_code == 403, (url, r.text[:500])
                assert C.MENSAGEM in r.text
                assert r.headers["Cache-Control"] == "private, no-store"
            for url in ("/fiscal?aba=tentativas&q=QA", "/fiscal?aba=habilitacao",
                        f"/fiscal/{rid}/danfe?formato=simplificado&baixar=1",
                        f"/fiscal/nfse-portal?vincular={rid}"):
                r = web_qa.get(url, follow_redirects=False)
                assert r.status_code == 403 and C.MENSAGEM in r.text
                assert r.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
