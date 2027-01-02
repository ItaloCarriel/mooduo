"""O papel gerente não pode ser adquirido pelo CRUD genérico."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
from uuid import uuid4

import pytest

from mooduo.orm import AccessError
from mooduo.orm import papel_servico_lab as P


@pytest.mark.parametrize("uid,sistema,empresa,usuario,modulo,gerente,esperado", [
    (None, False, True, (True, False), True, True, False),
    ("u", True, True, (True, False), True, True, False),
    ("u", False, False, (True, False), True, True, False),
    ("u", False, True, None, True, True, False),
    ("u", False, True, (True, True), True, True, False),
    ("u", False, True, (True, False), False, True, False),
    ("u", False, True, (True, False), True, False, True),
    ("u", False, True, (False, False), True, True, True),
    ("u", False, True, (False, False), True, False, False),
])
def test_autoridade_sem_fallback(monkeypatch, uid, sistema, empresa, usuario, modulo, gerente, esperado):
    conn = Mock()
    conn.execute.side_effect = [NS(fetchone=lambda: usuario), NS(fetchone=lambda: (1,) if gerente else None)]
    env = NS(conn=conn, user_id=uid, company_id="A", company_ids=["A"] if empresa else ["B"],
             acesso=NS(_sistema=sistema))
    monkeypatch.setattr(P, "_instalados", lambda _: {"mooduo_service"} if modulo else set())
    monkeypatch.setattr(P, "_desativados", lambda *_: set())
    assert P._autoridade(env) == esperado


def test_guarda_releitura_empresa_revogacao_e_modo_legado(monkeypatch):
    env = NS(conn=Mock(), company_id="A")
    actual = NS(ids=["r"])
    rec = NS(company_id="A", user_id="u")
    model = NS(env=env, ids=["r"], _travar_regra_mutacao_lab=Mock(), browse=Mock(return_value=[rec]))
    monkeypatch.setattr(P, "modo_lab", lambda _: False)
    auth = Mock(side_effect=AssertionError("não consultar legado"))
    monkeypatch.setattr(P, "_autoridade", auth)
    assert P.validar_mutacao(model, {"papel": "gerente"}, "write") is model
    P.validar_criacao(model, [{"user_id": "u"}])
    auth.assert_not_called()

    monkeypatch.setattr(P, "modo_lab", lambda _: True)
    model.browse.return_value = actual
    monkeypatch.setattr(P, "_autoridade", Mock(return_value=False))
    with pytest.raises(AccessError, match="gerente"):
        P.validar_mutacao(model, {"papel": "gerente"}, "write")
    model._travar_regra_mutacao_lab.assert_not_called()
    with pytest.raises(AccessError, match="gerente"):
        P.validar_criacao(model, [{"user_id": "u"}])

    monkeypatch.setattr(P, "_autoridade", Mock(return_value=True))
    with pytest.raises(AccessError, match="empresa ativa"):
        P.validar_mutacao(model, {"company_id": "B"}, "write")
    with pytest.raises(AccessError, match="empresa ativa"):
        P.validar_criacao(model, [{"company_id": "B", "user_id": "u"}])


def test_papeis_orm_acl_gerente_e_empresa(make_env, companies, monkeypatch):
    from mooduo.orm import Environment
    from mooduo.orm.registry import pre_write_hooks

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        env.conn.execute("INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,'mooduo_service',true) "
                         "ON CONFLICT (company_id,module) DO UPDATE SET ativo=true", (a,))

        def usuario(nome, empresas):
            return env["core.user"].create({"nome": nome, "login": "qa.role." + uuid4().hex[:10],
                                            "company_id": a, "company_ids": empresas,
                                            "nova_senha": "qa-descartavel-role"}).id

        gerente, atendente, alvo, alvo2 = [usuario("QA Papel " + str(i), [a, b]) for i in range(4)]
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=ANY(%s::uuid[])",
                         ([gerente, atendente, alvo, alvo2],))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA Papel", "qa-papel-" + gid.hex[:8]))
        env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                         "VALUES (%s,%s,'svc.papel',true,true,true,true)", (uuid4(), gid))
        for uid in (gerente, atendente):
            env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        M = env["svc.papel"]
        M.create({"user_id": gerente, "papel": "gerente"})
        rid = M.create({"user_id": atendente, "papel": "atendente"}).id
        outro = env.with_company(b)["svc.papel"].create({"user_id": alvo2, "papel": "atendente"}).id
        env.apply_db_context()
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        actor = Environment(env.conn, user_id=atendente, company_id=a, company_ids=[a,b], node_id=env.node_id)
        actor.apply_db_context()
        roles = actor["svc.papel"]
        assert roles.env.acesso.pode("svc.papel", "write")
        row = roles.browse([rid])
        for acao in (
            lambda: roles.create({"user_id": alvo, "papel": "gerente"}),
            lambda: row.write({"papel": "gerente"}),
            lambda: row._do_write({"papel": "gerente"}, "alterado"),
            lambda: row.archive(),
        ):
            with pytest.raises(AccessError, match="gerente"):
                acao()
        with actor.acesso.sistema(), pytest.raises(AccessError, match="gerente"):
            row.write({"papel": "gerente"})
        from mooduo.web.io_dados import importar_linhas

        cols = ["id", "papel"]
        imp = importar_linhas(actor, "svc.papel", cols, [[str(rid), "gerente"]], cols)
        assert imp["atualizados"] == imp["criados"] == 0
        assert imp["erros"] == [{"linha": 2, "mensagem": P._NEGADO}]
        assert roles.browse([rid]).papel == "atendente"

        g = Environment(env.conn, user_id=gerente, company_id=a, company_ids=[a,b], node_id=env.node_id)
        g.apply_db_context()
        roles = g["svc.papel"]
        assert P._autoridade(g)
        novo = roles.create({"user_id": alvo, "papel": "atendente"})
        assert novo.company_id == a
        novo.write({"papel": "gerente"})
        assert roles.browse([novo.id]).papel == "gerente"
        with pytest.raises(AccessError, match="empresa ativa"):
            roles.browse([outro]).write({"papel": "gerente"})
        with pytest.raises(AccessError, match="empresa ativa"):
            novo.write({"company_id": b})

        def injetar_empresa(model, vals):
            if model._name == "svc.papel":
                vals["company_id"] = b
        pre_write_hooks.append(injetar_empresa)
        try:
            with pytest.raises(AccessError, match="empresa ativa"):
                novo.write({"papel": "atendente"})
        finally:
            pre_write_hooks.remove(injetar_empresa)
        assert roles.browse([novo.id]).papel == "gerente"
        assert roles.browse([novo.id]).company_id == a
        with pytest.raises(AccessError, match="empresa ativa"):
            roles.browse([novo.id, outro]).archive()
        assert roles.browse([novo.id]).ativo
        novo.archive()
        assert not roles.browse([novo.id]).ativo
        env.apply_db_context()
        # Revogar papel, sem trocar Environment nem cache da ACL.
        env.conn.execute("UPDATE svc_papel SET ativo=false WHERE user_id=%s AND company_id=%s", (gerente, a))
        g.apply_db_context()
        with pytest.raises(AccessError, match="gerente"):
            roles.browse([rid]).write({"papel": "gerente"})
        env.apply_db_context()
