"""ACL de escrita negada antes de hooks privilegiados, em dados descartáveis."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm.registry import pre_write_hooks


def test_acl_modelo_antes_de_hook_e_arquivamento(make_env, companies, monkeypatch):
    with make_env("A", allowed="A") as env:
        a = companies["A"]
        conta = env["fin.grupo_conta"].create({"nome": "QA ACL antes de efeitos", "prefixo_inicial": "9.99"})
        user = env["core.user"].create({"nome": "QA ACL ordem", "login": "lab.ordem." + uuid4().hex[:10],
                                        "company_id": a, "company_ids": [a],
                                        "nova_senha": "descartavel-ordem-acl"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (user.id,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA ACL ordem", "qa-ordem-" + uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (user.id, gid))
        env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                         (uuid4(), gid, "fin.grupo_conta"))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        chamados = []

        def testemunha(records, vals):
            if records._name == "fin.grupo_conta":
                chamados.append(dict(vals))

        # Testemunha apenas observa; nenhum efeito externo.
        pre_write_hooks.append(testemunha)
        try:
            actor = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a], node_id=env.node_id)
            actor.apply_db_context()
            rec = actor["fin.grupo_conta"].browse([conta.id])
            assert rec
            with pytest.raises(AccessError):
                rec.write({"nome": "QA edição negada"})
            with pytest.raises(AccessError):
                rec.archive()
            assert chamados == []
            assert actor["fin.grupo_conta"].browse([conta.id]).nome == "QA ACL antes de efeitos"
            env.apply_db_context()
            env.conn.execute("UPDATE acesso_permissao SET perm_write=true WHERE grupo_id=%s AND model=%s",
                             (gid, "fin.grupo_conta"))
            actor = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a], node_id=env.node_id)
            actor.apply_db_context()
            rec = actor["fin.grupo_conta"].browse([conta.id])
            rec.write({"nome": "QA edição permitida"})
            assert chamados and rec.nome == "QA edição permitida"
        finally:
            pre_write_hooks.remove(testemunha)
            env.apply_db_context()


def test_regra_registro_contabil_antes_de_hooks_e_rollback(make_env, companies, monkeypatch):
    import json

    with make_env("A", allowed="A") as env:
        a = companies["A"]
        M = env["fin.grupo_conta"]
        permitido = M.create({"nome": "QA permitido", "prefixo_inicial": "9.97"})
        negado = M.create({"nome": "QA bloqueado", "prefixo_inicial": "9.98"})
        user = env["core.user"].create({"nome": "QA Regra", "login": "lab.regra." + uuid4().hex[:10],
                                        "company_id": a, "company_ids": [a],
                                        "nova_senha": "descartavel-regra-lab"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (user.id,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA Regra", "qa-regra-" + uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (user.id, gid))
        env.conn.execute(
            "INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_unlink) "
            "VALUES (%s,%s,%s,true,true,true)", (uuid4(), gid, "fin.grupo_conta"))
        env.conn.execute(
            "INSERT INTO acesso_regra(id,nome,model,grupo_id,dominio,perm_read,perm_create,perm_write,perm_unlink) "
            "VALUES (%s,%s,%s,%s,%s,false,false,true,true)",
            (uuid4(), "QA regra", "fin.grupo_conta", gid, json.dumps([["nome", "!=", "QA bloqueado"]])))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        chamados = []
        mudar_regra_tarde = False

        def testemunha(records, vals):
            if records._name != "fin.grupo_conta":
                return
            chamados.append(records.ids)
            if mudar_regra_tarde:
                # Simula um efeito interno que torna o próprio registro inelegível.
                # A checagem do UPDATE final deve falhar e reverter a transação.
                records.env.conn.execute("UPDATE fin_grupo_conta SET nome=%s WHERE id=%s",
                                         ("QA bloqueado", permitido.id))

        pre_write_hooks.append(testemunha)
        try:
            actor = Environment(env.conn, user_id=user.id, company_id=a, company_ids=[a], node_id=env.node_id)
            actor.apply_db_context()
            grupo = actor["fin.grupo_conta"]
            lote = grupo.browse([permitido.id, negado.id])
            assert set(lote.ids) == {permitido.id, negado.id}
            with pytest.raises(AccessError):
                lote.write({"nome": "QA lote não autorizado"})
            with pytest.raises(AccessError):
                lote.archive()
            assert chamados == []
            assert grupo.browse([permitido.id]).nome == "QA permitido"
            assert grupo.browse([negado.id]).nome == "QA bloqueado"
            mudar_regra_tarde = True
            with pytest.raises(AccessError):
                grupo.browse([permitido.id]).write({"nome": "QA não deve gravar"})
            assert chamados
            assert grupo.browse([permitido.id]).nome == "QA permitido"
            mudar_regra_tarde = False
            grupo.browse([permitido.id]).write({"nome": "QA editado"})
            assert grupo.browse([permitido.id]).nome == "QA editado"
        finally:
            pre_write_hooks.remove(testemunha)
            env.apply_db_context()
