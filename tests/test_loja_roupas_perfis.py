"""Loja de roupas, Fase C: papéis Vendedor e Estoquista ao lado do par Usuário/Administrador do aplicativo.

Vendedor vê cadastros e vendas, mas não altera modelo nem estoque; Estoquista cadastra modelos e variações e vê o estoque,
sem relatório de vendas; Administrador da loja faz tudo. Quem já era Usuário continua com tudo o que tinha.
"""

from __future__ import annotations

import contextlib
import types
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_loja_roupas import servico as L
from mooduo.addons.mooduo_loja_roupas.acesso import exigir_vendas, pode_ver_vendas
from mooduo.addons.mooduo_settings import acesso_padrao as P
from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm.acesso import Acesso

from .test_loja_roupas_telas import MODULO, _chave_do_admin, _segmento

APP = ("loja_roupas", "Loja de roupas")


def _gid(conn, nome):
    return conn.execute("SELECT id FROM acesso_grupo WHERE categoria='loja_roupas' AND nome=%s", (nome,)).fetchone()[0]


def _usuario_com(env, login, *papeis):
    """Usuário só com os grupos da loja pedidos (sem os grupos padrão)."""
    u = env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
    env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
    for p in papeis:
        env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (_gid(env.conn, p), u.id))
    return u


def _como(env, usuario):
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=env.node_id, node_tag=env.node_tag)
    e.apply_db_context()
    return e


def _modelo(env, ref):
    return env["loja.modelo"].create({"nome": f"Vestido {ref}", "referencia": ref, "preco_base": D("99.90"),
                                      "grade_ids": [{"tipo": "tamanho", "valor": "P"}, {"tipo": "cor", "valor": "Rosa"}]})


def test_grupos_criados_e_idempotentes(make_env):
    with make_env("A") as env:
        P.garantir(env.conn, [APP])
        assert P.garantir(env.conn, [APP])["grupos"] == 0
        nomes = {r[0] for r in env.conn.execute("SELECT nome FROM acesso_grupo WHERE categoria='loja_roupas' AND ativo")}
        assert {"Usuário", "Administrador", "Vendedor", "Estoquista"} <= nomes
        perms = {(r[0], r[1]): r[2:] for r in env.conn.execute(
            """SELECT g.nome, p.model, p.perm_read, p.perm_write, p.perm_create, p.perm_unlink
                 FROM acesso_permissao p JOIN acesso_grupo g ON g.id = p.grupo_id WHERE g.categoria='loja_roupas'""")}
        assert perms[("Vendedor", "loja.modelo")] == (True, False, False, False)
        assert perms[("Estoquista", "loja.modelo")] == (True, True, True, False)
        for g in ("Usuário", "Administrador"):
            assert all(perms[(g, m)] == (True, True, True, True) for m in P.MODELOS_LOJA_ROUPAS)
        n = env.conn.execute("SELECT count(*) FROM acesso_permissao").fetchone()[0]
        P.garantir(env.conn, [APP])
        assert env.conn.execute("SELECT count(*) FROM acesso_permissao").fetchone()[0] == n     # não refaz


def test_vendedor_nao_altera_cadastro_de_modelo_mas_ve_as_vendas(make_env):
    with make_env("A") as env:
        P.garantir(env.conn, [APP])
        modelo = _modelo(env, "VEND")
        ev = _como(env, _usuario_com(env, "vend.loja", "Vendedor"))
        assert ev["loja.modelo"].search(Filter.eq("id", modelo.id))                      # vê o modelo
        with pytest.raises(AccessError):
            ev["loja.modelo"].create({"nome": "Saia", "referencia": "SAIA"})
        with pytest.raises(AccessError):
            ev["loja.modelo"].browse([modelo.id]).write({"nome": "Outro nome"})
        with pytest.raises(AccessError):
            L.gerar_variacoes(ev, modelo.id)                                             # nem gera variação (estoque/SKU)
        assert pode_ver_vendas(ev.acesso)
        exigir_vendas(ev)


def test_estoquista_cadastra_mas_nao_ve_relatorio_de_vendas(make_env):
    with make_env("A") as env:
        P.garantir(env.conn, [APP])
        ee = _como(env, _usuario_com(env, "estq.loja", "Estoquista"))
        modelo = _modelo(ee, "ESTQ")
        ee["loja.modelo"].browse([modelo.id]).write({"nome": "Vestido longo"})
        assert ee["loja.variacao"].search(Filter.TRUE) is not None
        assert not pode_ver_vendas(ee.acesso)
        with pytest.raises(AccessError):
            exigir_vendas(ee)
        with pytest.raises(AccessError):
            ee["loja.modelo"].browse([modelo.id]).arquivar() if hasattr(ee["loja.modelo"], "arquivar") else \
                ee.acesso.exigir("loja.modelo", "unlink")                                # arquivar fica com o Administrador


def test_administrador_da_loja_e_usuario_acessam_tudo(make_env):
    with make_env("A") as env:
        P.garantir(env.conn, [APP])
        for login, grupo in (("adm.loja", "Administrador"), ("usr.loja", "Usuário")):
            e = _como(env, _usuario_com(env, login, grupo))
            m = _modelo(e, login.replace(".", "").upper())
            e["loja.modelo"].browse([m.id]).write({"nome": f"Vestido {login}"})
            for model in P.MODELOS_LOJA_ROUPAS:
                for perm in ("read", "write", "create", "unlink"):
                    assert e.acesso.pode(model, perm), (login, model, perm)
            assert pode_ver_vendas(e.acesso)
            assert e.acesso.app_visivel("loja_roupas")


def test_quem_nao_tem_grupo_da_loja_nao_ve_e_menus_seguem_o_papel(make_env):
    from mooduo.web.app import APPS, _restringir_apps, _restringir_vendas_da_loja

    with make_env("A") as env:
        P.garantir(env.conn, [APP])
        nenhum = _usuario_com(env, "nada.loja")
        en = _como(env, nenhum)
        assert not en.acesso.app_visivel("loja_roupas") and not pode_ver_vendas(en.acesso)
        with pytest.raises(AccessError):
            en["loja.modelo"].search(Filter.TRUE)
        loja = [a for a in APPS if a["key"] == "loja_roupas"]

        def menus(u):
            apps = _restringir_apps(env.conn, u.id, loja)
            _restringir_vendas_da_loja(env.conn, u.id, apps)
            return {h for a in apps for _l, h in a["menus"]}

        vend, estq = _usuario_com(env, "vmenu.loja", "Vendedor"), _usuario_com(env, "emenu.loja", "Estoquista")
        assert {"/loja-roupas/relatorios", "/loja-roupas/clientes", "/loja-roupas/modelos"} <= menus(vend)
        assert "/loja-roupas/relatorios" not in menus(estq) and "/loja-roupas/clientes" not in menus(estq)
        assert {"/loja-roupas/modelos", "/loja-roupas/estoque"} <= menus(estq)
        assert any(h == "/loja-roupas/relatorios" for _l, h in loja[0]["menus"])        # APPS global intacto
        assert {a["key"] for a in _restringir_apps(env.conn, nenhum.id, loja)} == set()


def test_outros_apps_e_tela_de_apps_nao_mudam(make_env):
    """Os papéis novos só têm permissão nos cadastros da loja: nenhum cadastro de outro app passou a ter regra."""
    with make_env("A") as env:
        P.garantir(env.conn, [APP, ("vendas", "Vendas")])
        fora = env.conn.execute(
            """SELECT DISTINCT p.model FROM acesso_permissao p JOIN acesso_grupo g ON g.id = p.grupo_id
                WHERE g.categoria = 'loja_roupas' AND p.model NOT LIKE 'loja.%%'""").fetchall()
        assert fora == []
        u = _usuario_com(env, "misto.loja", "Estoquista")
        env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) SELECT id, %s FROM acesso_grupo "
                         "WHERE categoria='vendas' AND nome='Usuário'", (u.id,))
        ac = Acesso(types.SimpleNamespace(conn=env.conn, user_id=u.id))
        assert ac.app_visivel("vendas") and ac.pode("core.produto", "read")


# --------------------------------------------------------------------------- pelas telas (login de verdade)
@contextlib.contextmanager
def _logado_como(conn, companies, papel):
    """Usuário gravado (com senha) na empresa do admin, só com o papel da loja; apagado no fim."""
    from mooduo.security import hash_password
    from mooduo.web import app as W

    W.carregar_rotas(MODULO)
    cid = companies[_chave_do_admin(conn, companies)]
    uid, login = uuid.uuid4(), "loja" + uuid.uuid4().hex[:8]
    with TestClient(W.app) as c:                       # a subida garante os grupos dos aplicativos instalados
        with conn.transaction():
            conn.execute("INSERT INTO core_user (id, login, nome, password_hash, company_id) VALUES (%s,%s,%s,%s,%s)",
                         (uid, login, "Papel " + papel, hash_password("senha-teste-1"), cid))
            conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)", (uid, cid))
            conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))
            conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (_gid(conn, papel), uid))
        try:
            assert c.post("/login", data={"login": login, "senha": "senha-teste-1"}, follow_redirects=False).status_code == 303
            yield c
        finally:
            with db.init_pool().connection() as limpa, limpa.transaction():
                limpa.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))
                limpa.execute("UPDATE core_user SET ativo = false WHERE id = %s", (uid,))


def test_estoquista_recebe_403_no_relatorio_e_abre_o_estoque(conn, companies):
    with _segmento(conn, companies, "vestuario"), _logado_como(conn, companies, "Estoquista") as c:
        assert c.get("/loja-roupas/estoque").status_code == 200
        assert c.get("/loja-roupas/modelos/novo").status_code == 200
        r = c.get("/loja-roupas/relatorios")
        assert r.status_code == 403 and "vendas da loja" in r.text
        assert c.get("/loja-roupas/clientes").status_code == 403


def test_vendedor_abre_relatorio_e_nao_salva_modelo(conn, companies):
    with _segmento(conn, companies, "vestuario"), _logado_como(conn, companies, "Vendedor") as c:
        r = c.get("/loja-roupas/relatorios")
        assert r.status_code == 200 and "Curva ABC" in r.text
        assert c.get("/loja-roupas/clientes").status_code == 200
        r = c.post("/loja-roupas/modelos", data={"nome": "Blusa Vendedor", "referencia": "BLVEND"}, follow_redirects=False)
        assert r.status_code in (200, 303, 403)
        with db.init_pool().connection() as c2:
            assert c2.execute("SELECT 1 FROM loja_modelo WHERE referencia = 'BLVEND'").fetchone() is None
