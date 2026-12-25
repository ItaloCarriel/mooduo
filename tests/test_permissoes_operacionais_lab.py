"""Ensaio integrado, sempre com banco/empresas/atores sintéticos."""
from decimal import Decimal

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O


def _usuario(env, nome, admin=False):
    return env["core.user"].create({
        "nome": nome, "login": nome, "company_id": env.company_id,
        "company_ids": [env.company_id], "nova_senha": "teste-descartavel-2026", "is_admin": admin,
    })


def _como(env, user):
    outro = Environment(env.conn, user_id=user.id, company_id=env.company_id,
                        company_ids=env.company_ids, node_id=env.node_id, node_tag=env.node_tag)
    outro.apply_db_context()
    return outro


def test_lab_pdv_grupos_explicitos_inativos_heranca_revogacao(make_env, monkeypatch):
    with make_env("A") as env:
        env.conn.execute(
            """INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_pos_retail', true)
               ON CONFLICT (company_id, module) DO UPDATE SET ativo=true""", (env.company_id,))
        u = _usuario(env, "liberacao.pdv")
        admin = _usuario(env, "liberacao.admin", admin=True)
        grupo_pai = env["acesso.grupo"].create({"nome": "Perfil teste", "categoria": "lab.acessos"})
        prod = env["core.produto"].create({"sku": "LAB-PERM-1", "nome": "Produto laboratório", "preco_base": 20})
        caixa = env["fin.caixa"].create({"codigo": "LAB-PERM", "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id,
                                             "descricao": prod.nome, "quantidade": 3, "preco_unitario": 20})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        grants = O.grupos_do_lab(env.conn)
        assert set(grants) == {"pdv.retirar_item", "pdv.reduzir_quantidade"}
        assert O.grupos_do_lab(env.conn) == grants
        e = _como(env, u)
        assert not O.permitido(e, "pdv.retirar_item") and not O.permitido(e, "pdv.reduzir_quantidade")
        linha = e["pos.venda_item"].browse([item.id])
        with pytest.raises(AccessError, match="reduzir quantidade"):
            linha.write({"quantidade": 2})
        with pytest.raises(AccessError, match="excluir item"):
            linha.unlink()
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("3")
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grupo_pai.id))
        env.conn.execute("INSERT INTO acesso_grupo_implica (grupo_id, implica_id) VALUES (%s,%s)",
                         (grupo_pai.id, grants["pdv.reduzir_quantidade"]))
        assert O.permitido(e, "pdv.reduzir_quantidade")
        linha.write({"quantidade": 2})
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("2")
        env.conn.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (grupo_pai.id,))
        assert not O.permitido(e, "pdv.reduzir_quantidade")
        with pytest.raises(AccessError):
            linha.write({"quantidade": 1})
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.retirar_item"]))
        assert O.permitido(e, "pdv.retirar_item")
        assert not O.permitido(e, "catalogo.ver_custo")  # ainda não integrado
        env.conn.execute("UPDATE core_company_module SET ativo=false WHERE company_id=%s AND module='mooduo_pos_retail'",
                         (env.company_id,))
        assert not O.permitido(e, "pdv.retirar_item")
        assert not O.permitido(_como(env, admin), "pdv.retirar_item")
        env.conn.execute("UPDATE core_company_module SET ativo=true WHERE company_id=%s AND module='mooduo_pos_retail'",
                         (env.company_id,))
        assert O.permitido(_como(env, admin), "pdv.retirar_item")
        e.apply_db_context()
        e["pos.venda_item"].browse([item.id]).unlink()
        assert not e["pos.venda_item"].browse([item.id])


def test_lab_nao_habilita_banco_normal(monkeypatch):
    class ConexaoFicticia:
        def execute(self, _sql):
            return self

        def fetchone(self):
            return ("mooduo",)

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    assert not O.modo_lab(ConexaoFicticia())
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with pytest.raises(AccessError, match="banco de teste"):
        O.modo_lab(ConexaoFicticia())
