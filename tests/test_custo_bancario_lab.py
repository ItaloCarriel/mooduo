"""Canais bancários e devolução, sem importar extrato, cobrar ou devolver."""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_rotas_extrato_e_devolucao_recusadas_antes_dos_servicos(web_qa, monkeypatch):  # noqa: F811
    from mooduo.web import custo_financeiro_lab as C, devolucao_web as D, extrato_web as X

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca(*args, **kwargs):
        pytest.fail("Rota bancária ou devolução em revisão chamou serviço não autorizado.")

    for name in ("_extrato", "importar", "ficha", "conciliar_linha", "conciliar_sugestoes"):
        monkeypatch.setattr(X, name, nunca)
    for name in ("_do_pedido", "_form", "_criar"):
        monkeypatch.setattr(D, name, nunca)
    rid = str(uuid4())
    urls = {(method, r.path.format(eid=rid, rid=rid, fid=rid))
            for router in (X.router, D.router) for r in router.routes for method in r.methods}
    assert len(urls) == 14
    base = "/financeiro/contas-bancarias"
    urls.update({
        ("GET", base), ("GET", base + "/novo"), ("GET", f"{base}/{rid}"),
        ("POST", base), ("POST", f"{base}/{rid}"), ("POST", base + "/arquivar"),
        ("POST", f"{base}/{rid}/arquivar"), ("GET", base + "/importar"),
        ("POST", base + "/exportar"), ("POST", base + "/modelo"),
    })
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
                assert (E.MENSAGEM_FINANCEIRO if url.startswith(base) else C.MENSAGEM) in resp.text
            for model in E.MODELOS_BANCARIOS:
                resp = web_qa.get("/api/relacao", params={"model": model}, follow_redirects=False)
                assert resp.status_code == 403 and E.MENSAGEM_FINANCEIRO in resp.text
                assert resp.headers["Cache-Control"] == "private, no-store"
                resp = web_qa.get(f"/selecionar/{model}", follow_redirects=False)
                assert resp.status_code == 403 and E.MENSAGEM_FINANCEIRO in resp.text
                resp = web_qa.post("/api/relacao", json={"model": model, "name": "QA"}, follow_redirects=False)
                assert resp.status_code == 422 and not resp.json()["ok"]
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))


def test_lab_bancario_escopo_projecao_acl_e_exportacao(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_settings import relatorio as R
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web import custo_exportacao_lab as EX

    with make_env("A", allowed="AB") as env:
        ids = {model: [] for model in E.MODELOS_BANCARIOS}
        for cid, valor in ((companies["A"], Decimal("544.19")), (companies["B"], Decimal("977.31"))):
            e = env.with_company(cid)
            conta = e["fin.conta_bancaria"].create({"nome": "QA-oculto", "numero_conta": "QA-segredo"})
            conexao = e["fin.conexao_bancaria"].create({
                "nome": "QA-oculto", "conta_bancaria_id": conta.id, "provedor": "qa-ficticio",
                "segredo_ref": "QA-segredo",
            })
            mov = e["fin.movimento"].create({"tipo": "compra", "data": date(2026, 12, 27), "valor_total": valor})
            extrato = e["fin.extrato"].create({
                "conta_bancaria_id": conta.id, "nome": "QA-oculto", "formato": "csv",
                "saldo_final": valor, "conta_arquivo": "QA-segredo",
            })
            linha = e["fin.extrato_bancario"].create({
                "conta_bancaria_id": conta.id, "extrato_id": extrato.id, "conexao_id": conexao.id,
                "identificador_externo": uuid4().hex, "data": date(2026, 12, 27),
                "tipo": "debito", "valor": valor, "movimento_id": mov.id, "descricao": "QA-oculto",
            })
            conc = e["fin.conciliacao_bancaria"].create({
                "extrato_id": linha.id, "movimento_id": mov.id, "diferenca": valor, "observacao": "QA-oculto",
            })
            pix = e["fin.cobranca_pix"].create({
                "conexao_id": conexao.id, "provedor": "qa-ficticio", "txid": uuid4().hex,
                "idempotency_key": uuid4().hex, "valor": valor, "payload": {"oculto": "QA-segredo"},
            })
            evt = e["fin.evento_webhook_bancario"].create({
                "conexao_id": conexao.id, "provedor": "qa-ficticio", "chave_evento": uuid4().hex,
                "corpo": {"oculto": "QA-segredo"}, "hash_corpo": "a" * 64,
            })
            for rec in (conta, conexao, extrato, linha, conc, pix, evt):
                ids[rec._name].append(rec.id)
        # Uma linha importada de arquivo exige extrato_id; conexão e movimento são opcionais.
        solta = env["fin.extrato_bancario"].create({
            "conta_bancaria_id": ids["fin.conta_bancaria"][0], "extrato_id": ids["fin.extrato"][0],
            "identificador_externo": uuid4().hex,
            "data": date(2026, 12, 27), "tipo": "credito", "valor": Decimal("55.12"),
        })
        actor_id = env["core.user"].create({
            "nome": "Bancário QA", "login": "lab.banco." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-bancario-lab",
        }).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (actor_id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Bancário", "qa-banco-" + uuid4().hex[:8]))
        for modelo in {*ids, "fin.movimento", "fin.parcela"}:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (actor_id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        sigilos = {
            "fin.conta_bancaria": ["nome", "numero_conta", "titular"],
            "fin.conexao_bancaria": ["segredo_ref", "client_id", "certificado_ref"],
            "fin.extrato": ["saldo_final", "conta_arquivo"],
            "fin.extrato_bancario": ["valor", "saldo", "descricao", "txid"],
            "fin.conciliacao_bancaria": ["diferenca", "observacao", "confianca"],
            "fin.cobranca_pix": ["valor", "payload", "pix_copia_cola"],
            "fin.evento_webhook_bancario": ["corpo", "hash_corpo", "chave_evento"],
        }
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (actor_id, gids[k]))
            actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                                company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
            actor.apply_db_context()
            for model, v in ids.items():
                M = actor[model]
                dom = Filter.in_("id", v)
                assert M.search(dom).ids == v[:1] and M.search_count(dom) == 1
                rows = M.browse(v).read()
                assert [row["id"] for row in rows] == v[:1]
                assert not set(sigilos[model]) & rows[0].keys()
                for campo in sigilos[model]:
                    for action in (lambda: M.search(Filter.eq(campo, None)), lambda: M.search(dom, order=campo),
                                   lambda: M.sum_of(campo, dom)):
                        with pytest.raises(AccessError):
                            action()
                assert ST.ativo(M)
                assert all(not EX.caminho_permitido(actor, registry.get(model), n) for n in M._fields)
                with pytest.raises(SandboxError, match="Documentos financeiros"):
                    SafeModel(actor, model, writable=True)._create({})
                with pytest.raises(AccessError, match="Documentos financeiros"):
                    R.conteudo_do_relatorio(actor, model, None)
            assert actor["fin.extrato_bancario"].browse([solta.id]).read()[0]["id"] == solta.id
            env.apply_db_context()
        # Mesmo a ACL do filho não substitui a leitura do pai/conta.
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model='fin.conta_bancaria'",
                         (grupo,))
        actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        actor.apply_db_context()
        with pytest.raises(AccessError):
            actor["fin.conciliacao_bancaria"].search(Filter.in_("id", ids["fin.conciliacao_bancaria"]))
        env.apply_db_context()
