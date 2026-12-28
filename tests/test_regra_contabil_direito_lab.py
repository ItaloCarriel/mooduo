"""Ajuste de regra contábil por grupo, cenário PostgreSQL descartável."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O
from mooduo.orm.safe_api import SafeModel
from mooduo.orm.safe_eval import SandboxError
from mooduo.web.io_dados import importar_linhas


def test_ajuste_regras_contabeis_grupo_empresa_e_seed(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_financeiro import regras_contabeis as RC

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        ea, eb = env.with_company(a), env.with_company(b)
        regra = {"codigo": "QA_" + uuid4().hex[:12], "nome": "QA regra", "regime": "todos",
                 "lancamento": "configurada"}
        ra = ea["fin.regra_contabil"].create(regra)
        rb = eb["fin.regra_contabil"].create(regra)
        ca = ea["fin.conta"].create({"codigo": "9.99.90.001", "nome": "QA conta A", "tipo": "asset_current"})
        cb = eb["fin.conta"].create({"codigo": "9.99.90.002", "nome": "QA conta B", "tipo": "asset_current"})
        cg = ea["fin.conta"].create({"codigo": "9.99.90.003", "nome": "QA conta global", "tipo": "asset_current",
                                    "shared": True})
        co = ea["fin.conta"].create({"codigo": "9.99.90.004", "nome": "QA conta obsoleta", "tipo": "asset_current",
                                    "obsoleta": True})
        cx = ea["fin.conta"].create({"codigo": "9.99.90.005", "nome": "QA conta arquivada", "tipo": "asset_current"})
        cx.archive()
        user = env["core.user"].create({"nome": "QA Regra Contábil", "login": "lab.ctb." + uuid4().hex[:10],
                                        "company_id": a, "company_ids": [a, b],
                                        "nova_senha": "descartavel-regra-contabil"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (user.id,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA Contábil", "qa-ctb-" + uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (user.id, gid))
        for nome in ("fin.regra_contabil", "fin.conta"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(), gid, nome))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        direito = O.grupos_regras_contabeis_parcial_do_lab(env.conn)["financeiro.ajustar_regra_contabil"]
        actor = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        actor.apply_db_context()
        M = actor["fin.regra_contabil"]
        with pytest.raises(AccessError):
            M.browse([ra.id]).write({"justificativa": "QA sem direito"})
        with pytest.raises(SandboxError):
            SafeModel(actor, M._name, writable=True)._browse([ra.id])._write({"justificativa": "QA Studio"})
        # Importador real: mesma ACL, sem elevar o usuário para atualizar planilha.
        colunas = ["id", "justificativa"]
        resultado = importar_linhas(actor, M._name, colunas, [[str(ra.id), "QA importação negada"]], colunas)
        assert resultado["atualizados"] == resultado["criados"] == 0
        assert len(resultado["erros"]) == 1
        assert "permissão para ajustar esta regra" in resultado["erros"][0]["mensagem"]
        assert M.browse([ra.id]).justificativa != "QA importação negada"
        # A semente real usa catálogo fixo e não precisa do grupo humano.
        # Recorte do catálogo descartável, sem novos lançamentos.
        formato = RC.REGRAS[0]
        codigo_novo = "QA_" + uuid4().hex[:12]
        monkeypatch.setattr(RC, "REGRAS", (formato._replace(codigo=regra["codigo"], regime="todos",
                                                          lancamento="automatico"),
                                          formato._replace(codigo=codigo_novo, regime="todos", debito=None, credito=None)))
        assert RC.semear_empresa(actor) == 1
        assert M.browse([ra.id]).lancamento == "automatico"
        assert RC.semear_empresa(actor) == 0
        env.apply_db_context()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (user.id, direito))
        actor = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        actor.apply_db_context()
        M = actor["fin.regra_contabil"]
        from mooduo.web.records import buscar_relacao

        for campo in ("conta_debito_id", "conta_credito_id"):
            opcoes = buscar_relacao(actor, "fin.conta", q="QA conta", limit=80,
                                   source="fin.regra_contabil", field=campo)
            ids = {i["id"] for i in opcoes["itens"]}
            assert {str(ca.id), str(cg.id)} <= ids
            assert not ({str(cb.id), str(co.id), str(cx.id)} & ids)
        # Cadastro geral mantém sua leitura permitida do plano, não herda o recorte da ficha.
        geral = buscar_relacao(actor, "fin.conta", q="QA conta", limit=80)
        assert str(co.id) in {i["id"] for i in geral["itens"]}
        for vals in ({"company_id": b}, {"regime": "normal"}, {"conta_debito_id": cb.id},
                     {"conta_debito_id": co.id}, {"conta_credito_id": cx.id}):
            with pytest.raises((AccessError, ValueError)):
                M.browse([ra.id]).write(vals)
        with pytest.raises(AccessError):
            M.browse([rb.id]).write({"justificativa": "QA fora da empresa ativa"})
        with pytest.raises(AccessError):
            M.browse([ra.id]).archive()
        with pytest.raises(AccessError):
            M.create({**regra, "codigo": "QA nova"})
        M.browse([ra.id]).write({"conta_debito_id": ca.id, "conta_credito_id": cg.id})
        SafeModel(actor, M._name, writable=True)._browse([ra.id])._write({"justificativa": "QA autorizado"})
        row = M.browse([ra.id])
        assert row.conta_debito_id == ca.id and row.conta_credito_id == cg.id
        assert row.justificativa == "QA autorizado"
        # Cada linha é atômica: uma atualização permitida, outra empresa recusada.
        resultado = importar_linhas(actor, M._name, colunas,
                                     [[str(ra.id), "QA importação autorizada"],
                                      [str(rb.id), "QA importação fora da empresa"]], colunas)
        assert resultado["atualizados"] == 1 and resultado["criados"] == 0
        assert len(resultado["erros"]) == 1
        assert "permissão para ajustar esta regra" in resultado["erros"][0]["mensagem"]
        assert M.browse([ra.id]).justificativa == "QA importação autorizada"
        assert M.browse([rb.id]).justificativa != "QA importação fora da empresa"
        nova = ["codigo", "nome", "regime", "lancamento", "justificativa"]
        resultado = importar_linhas(actor, M._name, nova,
                                     [["QA_" + uuid4().hex[:12], "QA nova", "todos", "configurada", "QA nova"]], nova)
        assert resultado["criados"] == 0 and len(resultado["erros"]) == 1
        assert "criar regras manualmente" in resultado["erros"][0]["mensagem"]
        # Mesmo tendo a liberação de ajuste, não pode mudar o regime em uma planilha.
        campos = ["id", "regime", "justificativa"]
        resultado = importar_linhas(actor, M._name, campos,
                                     [[str(ra.id), "normal", "QA estrutura negada"]], campos)
        assert resultado["atualizados"] == 0 and len(resultado["erros"]) == 1
        assert "alterar a estrutura" in resultado["erros"][0]["mensagem"]
        assert M.browse([ra.id]).regime == "todos"
        assert M.browse([ra.id]).justificativa == "QA importação autorizada"
        env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_write=false WHERE grupo_id=%s AND model=%s",
                         (gid, M._name))
        sem_acl = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a, b], node_id=env.node_id)
        sem_acl.apply_db_context()
        with pytest.raises(AccessError):
            sem_acl[M._name].browse([ra.id]).write({"justificativa": "QA ACL revogada"})
        resultado = importar_linhas(sem_acl, M._name, colunas,
                                     [[str(ra.id), "QA importação ACL revogada"]], colunas)
        assert resultado["atualizados"] == 0 and len(resultado["erros"]) == 1
        assert sem_acl[M._name].browse([ra.id]).justificativa == "QA importação autorizada"
        env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_write=true WHERE grupo_id=%s AND model=%s",
                         (gid, M._name))
        env.conn.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (direito,))
        actor.apply_db_context()
        with pytest.raises(AccessError):
            M.browse([ra.id]).write({"justificativa": "QA revogado"})
        env.apply_db_context()
