"""Fronteira HTTP de DF-e recebidos: dados e sessões exclusivamente sintéticos."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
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
            for modelo in E.MODELOS_DFE:
                for url, params in (("/api/relacao", {"model": modelo}),
                                    (f"/selecionar/{modelo}", {"preco": "valor"})):
                    r = web_qa.get(url, params=params, follow_redirects=False)
                    assert r.status_code == 403 and E.MENSAGEM_DFE in r.text
                    assert r.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_dfe_projecao_e_consulta_isolam_empresa_ativa(make_env, companies, monkeypatch):
    from decimal import Decimal

    from mooduo.addons.mooduo_settings import relatorio as R
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web import custo_exportacao_lab as EX

    with make_env("A", allowed="AB") as env:
        ids, erros = [], []
        for cid, valor in ((companies["A"], Decimal("732.19")), (companies["B"], Decimal("974.13"))):
            e = env.with_company(cid)
            chave = f"{uuid4().int:044d}"
            d = e["dfe.documento"].create({
                "servico": "nfe", "tipo": "nfe", "nsu": uuid4().hex,
                "chave": chave, "valor": valor, "xml": "<QA>conteudo-ficticio</QA>",
                "sha256": "0" * 64, "pdf": b"QA-ficticio",
            })
            err = e["dfe.erro"].create({
                "etapa": "documento", "chave": chave, "mensagem": "QA-valor-ficticio",
                "detalhe": "QA-detalhe", "conteudo": "QA-conteudo",
            })
            ids.append(d.id)
            erros.append(err.id)
        docs = env["dfe.documento"].browse(ids)
        err_records = env["dfe.erro"].browse(erros)
        assert set(docs.ids) == set(ids)
        assert any(r["valor"] == Decimal("974.13") for r in docs.read())
        u = env["core.user"].create({
            "nome": "QA DFe", "login": "lab.dfe." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-dfe-lab",
        })
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        actor = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        for grant in (False, True):
            if grant:
                for key in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (u.id, gids[key]))
            actor.apply_db_context()
            D, ER = actor["dfe.documento"], actor["dfe.erro"]
            dom = Filter.in_("id", ids)
            assert D.search(dom).ids == ids[:1]
            assert D.search_count(dom) == 1
            row = D.browse(ids).read()
            assert len(row) == 1 and row[0]["id"] == ids[0]
            assert not {"valor", "xml", "pdf", "sha256"} & row[0].keys()
            errs = ER.browse(erros).read()
            assert len(errs) == 1 and errs[0]["id"] == erros[0]
            assert not {"mensagem", "detalhe", "conteudo", "display_name"} & errs[0].keys()
            for campo in ("valor", "xml", "pdf"):
                with pytest.raises(AccessError):
                    D.search(Filter.eq(campo, None))
                with pytest.raises(AccessError):
                    D.search(dom, order=campo)
            with pytest.raises(AccessError):
                D.sum_of("valor", dom)
            for modelo in E.MODELOS_DFE:
                cls = registry.get(modelo)
                assert ST.ativo(actor[modelo])
                assert all(not EX.caminho_permitido(actor, cls, n) for n in cls._fields)
                with pytest.raises(SandboxError, match="Documentos fiscais recebidos"):
                    SafeModel(actor, modelo, writable=True)._create({})
                with pytest.raises(AccessError, match="Documentos fiscais recebidos"):
                    R.conteudo_do_relatorio(actor, modelo, None)
            env.apply_db_context()
        # Um recordset criado antes da revisão também revalida a empresa e omite valores.
        assert [r["id"] for r in docs.read()] == ids[:1]
        assert [r["id"] for r in err_records.read()] == erros[:1]
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        assert {r["id"]: r["valor"] for r in docs.read()}[ids[1]] == Decimal("974.13")
