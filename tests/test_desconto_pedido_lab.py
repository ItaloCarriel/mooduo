"""Cabeçalho de venda: direito granular soma-se ao limite nativo (só laboratório)."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm import operacoes as O
from mooduo.orm.registry import pre_write_hooks


def test_desconto_cabecalho_preserva_limite_e_empresa(make_env, companies, monkeypatch):
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        M = env["venda.pedido"]
        comum = M.create({"ref": "QA desconto"})
        outro = env.with_company(b)["venda.pedido"].create({"ref": "QA desconto B"})
        antigo = M.create({"ref": "QA desconto antigo", "desconto_percentual": D("15")})
        com_item = M.create({"ref": "QA desconto combinado", "item_ids": [("create", {
            "descricao": "Item sintético", "quantidade": D("1"), "preco_unitario": D("100"), "desconto": D("5")})]})
        item = env["venda.item"].search(Filter.eq("pedido_id", com_item.id))
        env.apply_db_context()
        uid = env["core.user"].create({"nome":"QA Vendedor", "login":"qa.pedido."+uuid4().hex[:10],
                                     "company_id":a, "company_ids":[a,b], "nova_senha":"qa-descartavel-pedido",
                                     "desconto_maximo_percentual": D("10")}).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid,"QA Pedido","qa-pedido-"+uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,gid))
        for modelo in ("venda.pedido", "venda.item"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                             "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(),gid,modelo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB","1")
        direito = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
        actor = Environment(env.conn,user_id=uid,company_id=a,company_ids=[a,b],node_id=env.node_id)
        actor.apply_db_context()
        M = actor["venda.pedido"]
        assert M.create({"ref":"QA normal"}).desconto_percentual == 0
        r = M.browse([comum.id])
        r.write({"ref":"QA comum atualizado"})
        with pytest.raises(AccessError, match="aumentar o desconto"):
            M.create({"ref":"QA negado","desconto_percentual":D("5")})
        with pytest.raises(AccessError, match="aumentar o desconto"):
            r.write({"desconto_percentual":D("5")})
        with pytest.raises(AccessError, match="aumentar o desconto"):
            r._do_write({"desconto_percentual":D("5")}, "alterado")
        with actor.acesso.sistema(), pytest.raises(AccessError, match="aumentar o desconto"):
            r.write({"desconto_percentual":D("5")})
        linha = actor["venda.item"].browse([item.id])
        with pytest.raises(AccessError, match="aumentar o desconto do item"):
            linha.write({"desconto": D("6")})
        with pytest.raises(AccessError, match="aumentar o desconto do item"):
            linha._do_write({"desconto": D("6")}, "alterado")
        with actor.acesso.sistema(), pytest.raises(AccessError, match="aumentar o desconto do item"):
            linha.write({"desconto": D("6")})
        with pytest.raises(AccessError, match="transferir um item com desconto"):
            linha.write({"pedido_id": comum.id})
        linha.write({"desconto": D("4")})
        assert actor["venda.item"].browse([item.id]).desconto == D("4")
        M.browse([antigo.id]).write({"desconto_percentual":D("12")})
        assert M.browse([antigo.id]).desconto_percentual == D("12")
        env.apply_db_context()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,direito))
        actor = Environment(env.conn,user_id=uid,company_id=a,company_ids=[a,b],node_id=env.node_id)
        actor.apply_db_context()
        M = actor["venda.pedido"]
        r = M.browse([comum.id])
        r.write({"desconto_percentual":D("5")})
        assert M.browse([comum.id]).desconto_percentual == D("5")
        assert M.create({"ref":"QA direito","desconto_percentual":D("10")}).desconto_percentual == D("10")
        for metodo in (r.write, lambda vals: r._do_write(vals, "alterado")):
            with pytest.raises(ValueError, match="seu limite de 10%"):
                metodo({"desconto_percentual":D("11")})
        linha = actor["venda.item"].browse([item.id])
        linha.write({"desconto": D("5")})
        assert actor["venda.item"].browse([item.id]).desconto == D("5")
        with pytest.raises(ValueError, match="seu limite de 10%"):
            M.browse([com_item.id]).write({"desconto_percentual":D("6")})
        M.browse([com_item.id]).write({"desconto_percentual": D("5")})
        with pytest.raises(ValueError, match="seu limite de 10%"):
            linha._do_write({"desconto": D("6")}, "alterado")
        with pytest.raises(AccessError, match="transferir um item com desconto"):
            linha.write({"pedido_id": comum.id})
        with pytest.raises(AccessError):
            M.browse([comum.id,outro.id]).write({"desconto_percentual":D("7")})
        assert M.browse([comum.id]).desconto_percentual == D("5")
        assert M.browse([outro.id]).desconto_percentual == 0
        env.apply_db_context()
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",(uid,direito))
        actor = Environment(env.conn,user_id=uid,company_id=a,company_ids=[a,b],node_id=env.node_id)
        actor.apply_db_context()
        M = actor["venda.pedido"]

        with pytest.raises(AccessError, match="aumentar o desconto do item"):
            actor["venda.item"].browse([item.id]).write({"desconto": D("6")})

        def injeta(registros, vals):
            if registros._name == "venda.item":
                vals["desconto"] = D("6")
            if registros._name == "venda.pedido":
                vals["desconto_percentual"] = D("8")
        pre_write_hooks.append(injeta)
        try:
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([comum.id]).write({"ref":"QA hook recusado"})
            with pytest.raises(AccessError, match="aumentar o desconto do item"):
                actor["venda.item"].browse([item.id]).write({"descricao": "QA hook recusado"})
        finally:
            pre_write_hooks.remove(injeta)
        assert M.browse([comum.id]).ref == "QA comum atualizado"
        assert M.browse([comum.id]).desconto_percentual == D("5")
        env.apply_db_context()
    with make_env("A") as env:
        assert env.conn.execute("SELECT id FROM acesso_grupo WHERE id=%s",(gid,)).fetchone() is None
        assert env.conn.execute("SELECT id FROM acesso_permissao WHERE grupo_id=%s",(gid,)).fetchone() is None
