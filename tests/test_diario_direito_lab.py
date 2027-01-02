"""Apenas dados de teste PostgreSQL; nenhum cadastro de produção."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O
from tests.qa_helpers import empresa_isolada, env_commit  # noqa: F401


def _grupo(env, uid):
    gid = uuid4()
    env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                     (gid, "QA Diário", "qa-dia-" + uuid4().hex[:8]))
    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
    env.conn.execute(
        "INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
        "VALUES (%s,%s,'fin.diario',true,true,true,true)", (uuid4(), gid))
    return gid


def _ator(env, uid, cid, empresas):
    actor = Environment(env.conn, user_id=uid, company_id=cid, company_ids=empresas, node_id=env.node_id)
    actor.apply_db_context()
    return actor


def test_renomear_diario_exige_direito_acl_empresa_e_nao_eleva_sistema(make_env, companies, monkeypatch):
    from mooduo.web.io_dados import importar_linhas

    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        da = env.with_company(a)["fin.diario"].create(
            {"codigo": "QA" + uuid4().hex[:8], "nome": "QA diário A", "tipo": "geral"})
        db = env.with_company(b)["fin.diario"].create(
            {"codigo": "QA" + uuid4().hex[:8], "nome": "QA diário B", "tipo": "geral"})
        env.apply_db_context()
        uid = env["core.user"].create({"nome": "QA Diário", "login": "lab.diario." + uuid4().hex[:10],
                                      "company_id": a, "company_ids": [a, b],
                                      "nova_senha": "descartavel-diario-lab"}).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid = _grupo(env, uid)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        direito = O.grupos_diarios_parcial_do_lab(env.conn)["financeiro.renomear_diario"]
        actor = _ator(env, uid, a, [a, b])
        M = actor["fin.diario"]
        rec = M.browse([da.id])
        assert rec and M.browse([db.id])
        with pytest.raises(AccessError):
            rec.write({"nome": "QA negado"})
        with actor.acesso.sistema(), pytest.raises(AccessError):
            rec.write({"nome": "QA sistema negado"})
        cols = ["id", "nome"]
        imp = importar_linhas(actor, "fin.diario", cols, [[str(da.id), "QA importação negada"]], cols)
        assert imp["atualizados"] == 0 and len(imp["erros"]) == 1
        assert rec.nome == "QA diário A"
        env.apply_db_context()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, direito))
        actor = _ator(env, uid, a, [a, b])
        M = actor["fin.diario"]
        rec = M.browse([da.id])
        for vals in ({"tipo": "venda"}, {"codigo": "QA outro"}, {"company_id": b},
                     {"conta_padrao_id": None}, {"nome": "QA nome", "conta_bancaria_id": None}, {}):
            with pytest.raises(AccessError):
                rec.write(vals)
        with pytest.raises(AccessError):
            rec._do_write({"codigo": "QA direto"}, "alterado")
        with pytest.raises(AccessError):
            rec._do_write({}, "reenviado")
        with pytest.raises(AccessError):
            M.browse([db.id]).write({"nome": "QA empresa errada"})
        with pytest.raises(AccessError):
            M.browse([da.id, db.id]).write({"nome": "QA lote negado"})
        assert M.browse([da.id]).nome == "QA diário A"
        assert M.browse([db.id]).nome == "QA diário B"
        rec.write({"nome": "QA nome novo"})
        assert M.browse([da.id]).nome == "QA nome novo"
        imp = importar_linhas(actor, "fin.diario", cols,
                              [[str(da.id), "QA importação permitida"], [str(db.id), "QA outra empresa"]], cols)
        assert imp["atualizados"] == 1 and len(imp["erros"]) == 1
        assert M.browse([da.id]).nome == "QA importação permitida"
        assert M.browse([db.id]).nome == "QA diário B"
        # Um hook privilegiado não pode ampliar os campos autorizados antes do SQL.
        from mooduo.orm.registry import pre_write_hooks

        codigo = M.browse([da.id]).codigo

        def ampliar(records, vals):
            if records._name == "fin.diario":
                vals["codigo"] = "QA injetado pelo hook"

        pre_write_hooks.append(ampliar)
        try:
            with pytest.raises(AccessError):
                M.browse([da.id]).write({"nome": "QA não deve persistir"})
        finally:
            pre_write_hooks.remove(ampliar)
        assert M.browse([da.id]).codigo == codigo
        assert M.browse([da.id]).nome == "QA importação permitida"
        env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_write=false WHERE grupo_id=%s", (gid,))
        actor = _ator(env, uid, a, [a, b])
        with pytest.raises(AccessError):
            actor["fin.diario"].browse([da.id]).write({"nome": "QA sem ACL"})
        env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_write=true WHERE grupo_id=%s", (gid,))
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, direito))
        actor = _ator(env, uid, a, [a, b])
        with pytest.raises(AccessError):
            actor["fin.diario"].browse([da.id]).write({"nome": "QA após revogação"})
        env.apply_db_context()


def test_fatura_cria_diario_sem_grupo_de_renomear(empresa_isolada, monkeypatch):
    # Empresa nova, sem diários de venda. A criação legítima não depende
    # da liberação de alterar nome e mantém a ACL nativa.
    from mooduo.addons.mooduo_fatura import servico as S
    from mooduo.orm import Filter

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    with env_commit(cid) as env:
        # ACLs não têm company_id: a limpeza da empresa isolada não remove
        # grupos/permissões globais. O savepoint deve desfazer esses registros
        # e o diário criado, mesmo quando o cenário termina com sucesso.
        acl_antes = {r[0] for r in env.conn.execute(
            "SELECT id FROM acesso_permissao WHERE model='fin.diario'").fetchall()}
        with env.conn.transaction(force_rollback=True):
            gid = _grupo(env, uid)
            actor = _ator(env, uid, cid, [cid])
            assert not actor["fin.diario"].search(Filter.eq("tipo", "venda"))
            monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
            dia = S.diario(actor, "venda")
            assert dia and dia.company_id == cid and dia.tipo == "venda"
            assert S.diario(actor, "venda").id == dia.id
            with pytest.raises(AccessError):
                dia.write({"nome": "QA sem direito"})
            env.apply_db_context()
        env.apply_db_context()
        assert env.conn.execute("SELECT id FROM acesso_grupo WHERE id=%s", (gid,)).fetchone() is None
        assert env.conn.execute("SELECT id FROM acesso_permissao WHERE grupo_id=%s", (gid,)).fetchone() is None
        assert env.conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE grupo_id=%s", (gid,)).fetchone() is None
        assert {r[0] for r in env.conn.execute(
            "SELECT id FROM acesso_permissao WHERE model='fin.diario'").fetchall()} == acl_antes
        assert not env["fin.diario"].browse([dia.id])


def test_sincronizacao_legada_real_sem_permitir_write_generico(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_fatura import sincronizacao as S

    with make_env("A", allowed="AB") as env:
        dia = env["fin.diario"].create({"codigo": "QA" + uuid4().hex[:8],
                                       "nome": "QA legado", "tipo": "geral"})
        env.conn.execute("UPDATE fin_diario SET hlc='' WHERE id=%s", (dia.id,))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with pytest.raises(AccessError):
            dia.write({})
        # O processo real de garantia usa a entrada privada somente para o diário legado.
        monkeypatch.setattr(S, "PUBLICADOS", ("fin.diario",))
        S.garantir(env.conn)
        env.apply_db_context()
        atual = env["fin.diario"].browse([dia.id])
        assert atual.hlc and atual.nome == "QA legado"
        with pytest.raises(AccessError):
            atual.write({})
