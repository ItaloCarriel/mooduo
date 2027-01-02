"""Projeção financeira e saídas genéricas, sem lançar faturas ou pagar."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, fields as F, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_financeiro_rotas_genericas_recusam_antes_do_handler(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def negado(r):
        assert r.status_code == 403, r.text[:500]
        assert r.headers["Cache-Control"] == "private, no-store"
        assert E.MENSAGEM_FINANCEIRO in r.text

    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for model in E.MODELOS_FINANCEIRO:
                negado(web_qa.get("/api/relacao", params={"model": model}, follow_redirects=False))
                negado(web_qa.get(f"/selecionar/{model}", params={"preco": "valor"}, follow_redirects=False))
                r = web_qa.post("/api/relacao", json={"model": model, "name": "QA"}, follow_redirects=False)
                assert r.status_code == 422 and not r.json()["ok"]
            negado(web_qa.get("/api/relacao", params={"model": "core.produto", "source": "fin.movimento_linha",
                                                      "field": "produto_id"}, follow_redirects=False))
            rid = uuid4()
            for base in ("/financeiro/movimentos", "/financeiro/lancamentos", "/financeiro/parcelas"):
                for method, path in (
                    ("GET", base), ("GET", base + "/novo"), ("GET", f"{base}/{rid}"),
                    ("POST", base), ("POST", f"{base}/{rid}"), ("POST", base + "/arquivar"),
                    ("POST", f"{base}/{rid}/arquivar"), ("GET", base + "/importar"),
                    ("POST", base + "/exportar"), ("POST", base + "/modelo"),
                ):
                    negado(web_qa.request(method, path, follow_redirects=False))
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))


def test_lab_financeiro_projecao_revalida_empresa_pai_acl_e_canais(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_settings import relatorio as R
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web import custo_exportacao_lab as EX

    with make_env("A", allowed="AB") as env:
        ids = {model: [] for model in E.MODELOS_FINANCEIRO}
        for cid, tipo, valor in (
            (companies["A"], "compra", Decimal("731.19")),
            (companies["B"], "venda", Decimal("974.13")),
        ):
            e = env.with_company(cid)
            mov = e["fin.movimento"].create({
                "tipo": tipo, "data": date(2026, 12, 27), "valor_total": valor, "nome": "QA-oculto",
            })
            ln = e["fin.movimento_linha"].create({
                "movimento_id": mov.id, "tipo_linha": "produto", "preco_unitario": valor, "nome": "QA-oculto",
            })
            p = e["fin.parcela"].create({
                "movimento_id": mov.id, "vencimento": date(2027, 1, 15), "valor": valor,
            })
            b = e["fin.parcela_boleto"].create({"parcela_id": p.id, "nome": "QA-oculto.pdf", "pdf": b"QA-oculto"})
            baix = e["fin.parcela_baixa"].create({"parcela_id": p.id, "pagamento_id": mov.id, "valor": valor})
            for rec in (mov, ln, p, b, baix):
                ids[rec._name].append(rec.id)
        # Linha de origem B sob empresa A (vínculo sem check_company no modelo).
        inconsistente = env["fin.movimento_linha"].create({
            "movimento_id": ids["fin.movimento"][1], "tipo_linha": "produto", "preco_unitario": 998,
        })
        ids["fin.movimento_linha"].append(inconsistente.id)
        old = {m: env[m].browse(v) for m, v in ids.items()}
        assert len(old["fin.movimento"].ids) == 2
        assert any(r["valor_total"] == Decimal("974.13") for r in old["fin.movimento"].read())

        actor_id = env["core.user"].create({
            "nome": "Financeiro QA", "login": "lab.fin." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-financeiro-lab",
        }).id
        # Direito de leitura dos cinco modelos, independente do grupo custo.
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (actor_id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Financeiro", "qa-fin-" + uuid4().hex[:8]))
        for modelo in ids:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                         (actor_id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        sigilos = {
            "fin.movimento": ("valor_total", "comissao_valor", "nome", "total_debito"),
            "fin.movimento_linha": ("preco_unitario", "debito", "credito", "total", "custo_adicional"),
            "fin.parcela": ("valor", "saldo", "pago", "boleto_codigo"),
            "fin.parcela_boleto": ("nome", "pdf"),
            "fin.parcela_baixa": ("valor",),
        }
        for grant in (False, True):
            if grant:
                for key in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (actor_id, gids[key]))
            actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                                company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
            actor.apply_db_context()
            for modelo, v in ids.items():
                M, dom = actor[modelo], Filter.in_("id", v)
                assert M.search(dom).ids == v[:1]
                assert M.search_count(dom) == 1
                rows = M.browse(v).read()
                assert [r["id"] for r in rows] == v[:1]
                assert not set(sigilos[modelo]) & rows[0].keys()
                for campo in sigilos[modelo]:
                    with pytest.raises(AccessError):
                        M.search(Filter.eq(campo, None))
                    # Um campo calculado não armazenado não tem SQL de soma.
                    if M._fields[campo].column:
                        with pytest.raises(AccessError):
                            M.search(dom, order=campo)
                        with pytest.raises(AccessError):
                            M.sum_of(campo, dom)
                cls = registry.get(modelo)
                assert ST.ativo(M)
                assert all(not EX.caminho_permitido(actor, cls, n) for n in cls._fields)
                with pytest.raises(SandboxError, match="Documentos financeiros"):
                    SafeModel(actor, modelo, writable=True)._create({})
                with pytest.raises(AccessError, match="Documentos financeiros"):
                    R.conteudo_do_relatorio(actor, modelo, None)
            cls = SimpleNamespace(_name="x_qa_fin", _fields={"fatura": F.Many2one("fin.movimento"), "nome": F.Char()})
            assert not EX.caminho_permitido(actor, cls, "fatura")
            assert not EX.caminho_permitido(actor, cls, "fatura/valor_total")
            assert EX.caminho_permitido(actor, cls, "nome")
            env.apply_db_context()
        # ACL nativa do pai continua aplicável, ainda que o filho tenha leitura.
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model='fin.movimento'",
                         (grupo,))
        actor = Environment(env.conn, user_id=actor_id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        actor.apply_db_context()
        # A ACL do pai nega leitura sem remover toda a tabela de permissões.
        with pytest.raises(AccessError):
            actor["fin.movimento_linha"].search(Filter.in_("id", ids["fin.movimento_linha"]))
        env.apply_db_context()
        # Recordset anterior também reconsulta, não retorna valores antigos.
        assert [r["id"] for r in old["fin.movimento"].read()] == ids["fin.movimento"][:1]
        assert "valor_total" not in old["fin.movimento"].read()[0]
        assert old["fin.movimento"]._records[0]["valor_total"] in (Decimal("731.19"), Decimal("974.13"))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        assert {r["id"]: r["valor_total"] for r in old["fin.movimento"].read()}[ids["fin.movimento"][1]] == Decimal("974.13")
