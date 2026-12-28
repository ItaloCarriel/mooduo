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
