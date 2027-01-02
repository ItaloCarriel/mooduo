"""Cenários PostgreSQL com transação descartável; nenhuma ACL pode persistir."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O
from mooduo.orm.registry import pre_write_hooks


def _ator(env, uid, cid, empresas):
    actor = Environment(env.conn, user_id=uid, company_id=cid, company_ids=empresas, node_id=env.node_id)
    actor.apply_db_context()
    return actor


def _conta(env, nome, *, shared=False):
    return env["fin.conta"].create({"codigo": "9.99.92." + str(uuid4().int % 1000000000),
                                    "nome": nome, "tipo": "asset_current", "shared": shared})


def test_nota_conta_grupo_acl_empresa_hook_e_revogacao(make_env, companies, monkeypatch):
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web.io_dados import importar_linhas

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        ca = _conta(env.with_company(a), "QA conta A")
        cb = _conta(env.with_company(b), "QA conta B")
        cg = _conta(env.with_company(a), "QA conta global", shared=True)
        env.apply_db_context()
        uid = env["core.user"].create({"nome": "QA Nota Conta", "login": "lab.contanota." + uuid4().hex[:10],
                                      "company_id": a, "company_ids": [a, b],
                                      "nova_senha": "descartavel-conta-nota"}).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA Nota", "qa-nota-" + uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        env.conn.execute(
            "INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
            "VALUES (%s,%s,'fin.conta',true,true,true,true)", (uuid4(), gid))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        direito = O.grupos_notas_contabeis_parcial_do_lab(env.conn)["financeiro.editar_observacao_conta"]
        actor = _ator(env, uid, a, [a, b])
        rec = actor["fin.conta"].browse([ca.id])
        with pytest.raises(AccessError):
            rec.write({"observacao": "QA sem direito"})
        with actor.acesso.sistema(), pytest.raises(AccessError):
            rec.write({"observacao": "QA sistema"})
        with pytest.raises(SandboxError):
            SafeModel(actor, "fin.conta", writable=True)._browse([ca.id])._write({"observacao": "QA Studio negado"})
        cols = ["id", "observacao"]
        imp = importar_linhas(actor, "fin.conta", cols, [[str(ca.id), "QA negada"]], cols)
        assert imp["atualizados"] == 0 and len(imp["erros"]) == 1
        env.apply_db_context()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, direito))
        actor = _ator(env, uid, a, [a, b])
        M = actor["fin.conta"]
        rec = M.browse([ca.id])
        assert M.browse([cb.id]) and M.browse([cg.id])
        antes = {k: rec._records[0][k] for k in ("codigo", "nome", "tipo", "grupo_id", "grupo_interno",
                                                  "traz_saldo_inicial", "conciliavel")}
        for vals in ({"observacao": "QA mistura", "tipo": "expense"},
                     {"observacao": "QA mistura", "nome": "QA outro"},
                     {"observacao": "QA mistura", "company_id": b}):
            with pytest.raises(AccessError):
                rec.write(vals)
        with pytest.raises(AccessError):
            rec._do_write({"observacao": "QA direto"}, "alterado")
        for ids in ([cb.id], [cg.id], [ca.id, cb.id]):
            with pytest.raises(AccessError):
                M.browse(ids).write({"observacao": "QA não permitida"})
        rec.write({"observacao": "QA nota autorizada"})
        assert M.browse([ca.id]).observacao == "QA nota autorizada"
        assert {k: M.browse([ca.id])._records[0][k] for k in antes} == antes
        SafeModel(actor, "fin.conta", writable=True)._browse([ca.id])._write({"observacao": "QA Studio autorizado"})
        assert M.browse([ca.id]).observacao == "QA Studio autorizado"
        imp = importar_linhas(actor, "fin.conta", cols,
                              [[str(ca.id), "QA importação permitida"], [str(cb.id), "QA outra empresa"]], cols)
        assert imp["atualizados"] == 1 and len(imp["erros"]) == 1

        def injetar(records, vals):
            if records._name == "fin.conta":
                vals["tipo"] = "expense"

        pre_write_hooks.append(injetar)
        try:
            with pytest.raises(AccessError):
                M.browse([ca.id]).write({"observacao": "QA não persistir"})
        finally:
            pre_write_hooks.remove(injetar)
        assert M.browse([ca.id]).observacao == "QA importação permitida"
        assert {k: M.browse([ca.id])._records[0][k] for k in antes} == antes
        # O gancho real recalcula grupo_interno. Se o dado anterior é incoerente,
        # a nota não pode corrigir estruturalmente a conta sem autorização própria.
        env.apply_db_context()
        env.conn.execute("UPDATE fin_conta SET grupo_interno='fora' WHERE id=%s", (ca.id,))
        actor = _ator(env, uid, a, [a, b])
        with pytest.raises(AccessError, match="revisão da estrutura"):
            actor["fin.conta"].browse([ca.id]).write({"observacao": "QA não corrige estrutura"})
        env.apply_db_context()
        assert env["fin.conta"].browse([ca.id]).grupo_interno == "fora"
        assert env["fin.conta"].browse([ca.id]).observacao == "QA importação permitida"
        env.conn.execute("UPDATE fin_conta SET grupo_interno=%s WHERE id=%s", (antes["grupo_interno"], ca.id))
        env.conn.execute("UPDATE acesso_permissao SET perm_write=false WHERE grupo_id=%s", (gid,))
        actor = _ator(env, uid, a, [a, b])
        with pytest.raises(AccessError):
            actor["fin.conta"].browse([ca.id]).write({"observacao": "QA sem ACL"})
        env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_write=true WHERE grupo_id=%s", (gid,))
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, direito))
        actor = _ator(env, uid, a, [a, b])
        with pytest.raises(AccessError):
            actor["fin.conta"].browse([ca.id]).write({"observacao": "QA após revogação"})
        env.apply_db_context()
    # ACL é global: provar que o rollback da fixture não vazou para os próximos testes.
    with make_env("A") as env:
        assert env.conn.execute("SELECT id FROM acesso_grupo WHERE id=%s", (gid,)).fetchone() is None
        assert env.conn.execute("SELECT id FROM acesso_permissao WHERE grupo_id=%s", (gid,)).fetchone() is None


def test_nota_nao_atrapalha_reclassificacao_e_conta_automatica_fatura(make_env, monkeypatch):
    from mooduo.addons.mooduo_fatura import servico as S

    with make_env("A") as env:
        ca = _conta(env, "QA antes de grupo")
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        # A reclassificação real, disparada pelo grupo, usa _do_write(grupo_id)
        # sem nota. Não precisa de um direito humano nem de bypass novo.
        grupo = env["fin.grupo_conta"].create({"nome": "QA grupo novo", "prefixo_inicial": ca.codigo})
        assert env["fin.conta"].browse([ca.id]).grupo_id == grupo.id
        with pytest.raises(AccessError):
            env["fin.conta"].browse([ca.id]).write({"observacao": "QA técnico não edita nota"})
        # Serviço real de fallback cria conta compartilhada e reutiliza o código.
        papel = "qa_fallback_" + uuid4().hex[:8]
        codigo = "9.99.93." + str(uuid4().int % 1000000000)
        monkeypatch.setitem(S.CONTAS, papel, (codigo, "QA conta automática", "asset_current"))
        monkeypatch.setattr(S.regras, "conta_do_papel", lambda *_: None)
        conta = S.conta(env, papel)
        assert conta and conta.codigo == codigo and conta.company_id is None
        assert S.conta(env, papel).id == conta.id
