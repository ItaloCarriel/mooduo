"""SPED: negar os caminhos brutos antes de consultar ou gerar arquivos."""
from uuid import uuid4

import pytest

from mooduo.orm import operacoes as O
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_sped_rotas_e_seletores(web_qa, monkeypatch):  # noqa: F811
    from mooduo.web import escrituracao_web as W

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca(*args, **kwargs):
        pytest.fail("O canal SPED em revisão chamou serviço não autorizado.")

    for nome in ("gerar", "_historico", "_contabilista"):
        monkeypatch.setattr(W, nome, nunca)
    rid = str(uuid4())
    urls = {(method, r.path.format(geracao_id=rid))
            for r in W.router.routes for method in r.methods}
    assert len(urls) == 4
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for method, url in sorted(urls):
                resp = web_qa.request(method, url, follow_redirects=False)
                assert resp.status_code == 403, resp.text[:500]
                assert resp.headers["Cache-Control"] == "private, no-store"
                assert E.MENSAGEM_ESCRITURACAO in resp.text
            for url in ("/fiscal/sped/geracoes", "/fiscal/sped/contabilistas"):
                resp = web_qa.get(url, follow_redirects=False)
                assert resp.status_code == 403, resp.text[:500]
            for model in E.MODELOS_ESCRITURACAO:
                resp = web_qa.get("/api/relacao", params={"model": model}, follow_redirects=False)
                assert resp.status_code == 403 and E.MENSAGEM_ESCRITURACAO in resp.text
                assert resp.headers["Cache-Control"] == "private, no-store"
                resp = web_qa.get(f"/selecionar/{model}", follow_redirects=False)
                assert resp.status_code == 403 and E.MENSAGEM_ESCRITURACAO in resp.text
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))


def test_lab_sped_projecao_empresa_e_acl_pai(make_env, companies, monkeypatch):
    from datetime import date

    from mooduo.orm import AccessError, Environment, Filter

    with make_env("A", allowed="AB") as env:
        geracoes, registros = [], []
        for cid in (companies["A"], companies["B"]):
            e = env.with_company(cid)
            geracao = e["escrituracao.geracao"].create({
                "tipo": "icms_ipi", "dt_ini": date(2026, 12, 1), "dt_fin": date(2026, 12, 31),
                "cod_ver": "QA", "guia": "QA-guia", "status": "gerado",
                "txt": "QA-conteudo", "relatorio": {"avisos": ["QA-relatorio"]},
            })
            rec = e["escrituracao.registro"].create({
                "geracao_id": geracao.id, "bloco": "0", "codigo": "0000", "ordem": 1,
                "linha": "QA-linha", "campos": {"sigilo": "QA-segredo"},
            })
            geracoes.append(geracao.id)
            registros.append(rec.id)
        actor_id = env["core.user"].create({
            "nome": "SPED QA", "login": "lab.sped." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-sped-lab",
        }).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (actor_id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA SPED", "qa-sped-" + uuid4().hex[:8]))
        for modelo in ("escrituracao.geracao", "escrituracao.registro"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (actor_id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (actor_id, gids[k]))
            actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                                company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
            actor.apply_db_context()
            for model, ids, sigilos in (
                ("escrituracao.geracao", geracoes, {"txt", "relatorio", "guia", "sha256"}),
                ("escrituracao.registro", registros, {"linha", "campos", "geracao_id"}),
            ):
                M = actor[model]
                dom = Filter.in_("id", ids)
                assert M.search(dom).ids == ids[:1] and M.search_count(dom) == 1
                rows = M.browse(ids).read()
                assert [row["id"] for row in rows] == ids[:1]
                assert not sigilos & rows[0].keys()
            env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "escrituracao.geracao"))
        actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        actor.apply_db_context()
        with pytest.raises(AccessError):
            actor["escrituracao.registro"].search(Filter.in_("id", registros))
        with pytest.raises(AccessError):
            actor["escrituracao.registro"].search_count(Filter.in_("id", registros))
        with pytest.raises(AccessError):
            actor["escrituracao.registro"].browse(registros).read()
        env.apply_db_context()
