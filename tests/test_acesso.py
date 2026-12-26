"""Controle de acesso por grupos: permissões por modelo, regras de registro, herança, aplicativos e papéis do restaurante."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import types

import pytest

from mooduo import db
from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm.acesso import Acesso
from mooduo.uuid7 import uuid7


def _usuario(env, login, admin=False):
    return env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                    "company_id": env.company_id, "is_admin": admin, "nova_senha": "senha123"})


def _grupo(env, nome, categoria="teste", **kw):
    return env["acesso.grupo"].create({"nome": nome, "categoria": categoria, **kw})


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _perm(env, grupo, modelo, r=0, w=0, c=0, u=0):
    return env["acesso.permissao"].create({"grupo_id": grupo.id, "model": modelo, "perm_read": bool(r), "perm_write": bool(w),
                                           "perm_create": bool(c), "perm_unlink": bool(u)})


def test_leitor_so_le_e_quem_nao_tem_grupo_nao_entra(make_env):
    with make_env("A") as env:
        mesa = env["rest.mesa"].create({"nome": "AC1", "lugares": 4})
        g = _grupo(env, "Leitor")
        _perm(env, g, "rest.mesa", r=1)
        ana, bia = _usuario(env, "ana.ac"), _usuario(env, "bia.ac")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", ([ana.id, bia.id],))   # sem os grupos padrão
        g.write({"usuario_ids": [ana.id]})
        e_ana, e_bia = _como(env, ana), _como(env, bia)
        assert e_ana["rest.mesa"].search(Filter.eq("nome", "AC1"))
        with pytest.raises(AccessError, match="criar"):
            e_ana["rest.mesa"].create({"nome": "AC2"})
        with pytest.raises(AccessError, match="alterar"):
            e_ana["rest.mesa"].browse([mesa.id]).write({"lugares": 6})
        with pytest.raises(AccessError, match="arquivar"):
            e_ana["rest.mesa"].browse([mesa.id]).archive()
        with pytest.raises(AccessError, match="ver"):
            e_bia["rest.mesa"].search(Filter.TRUE)                      # o cadastro tem permissões e ela não está em grupo nenhum
        assert env["rest.mesa"].search(Filter.eq("nome", "AC1"))        # o sistema (sem usuário) passa


def test_administrador_passa_por_tudo(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Ninguem")
        _perm(env, g, "rest.mesa")                                      # ninguém pode nada
        adm = _usuario(env, "adm.ac", admin=True)
        e = _como(env, adm)
        e["rest.mesa"].create({"nome": "ADM1"})
        assert e["rest.mesa"].search(Filter.eq("nome", "ADM1"))


def test_grupos_somam_e_um_grupo_inclui_o_outro(make_env):
    with make_env("A") as env:
        mesa = env["rest.mesa"].create({"nome": "AC3", "lugares": 4})
        ler, escrever = _grupo(env, "Ler"), _grupo(env, "Escrever")
        _perm(env, ler, "rest.mesa", r=1)
        _perm(env, escrever, "rest.mesa", w=1)
        chefe = _grupo(env, "Chefe", implica_ids=[ler.id, escrever.id])
        so_ler, os_dois = _usuario(env, "so.ler"), _usuario(env, "dois.ac")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", ([so_ler.id, os_dois.id],))
        ler.write({"usuario_ids": [so_ler.id]})
        chefe.write({"usuario_ids": [os_dois.id]})                      # Chefe inclui os dois (herança)
        with pytest.raises(AccessError):
            _como(env, so_ler)["rest.mesa"].browse([mesa.id]).write({"lugares": 8})
        e = _como(env, os_dois)
        e["rest.mesa"].browse([mesa.id]).write({"lugares": 8})          # alterar vem do grupo incluído
        assert e["rest.mesa"].browse([mesa.id]).lugares == 8


def test_regra_de_registro_de_grupo_e_global(make_env):
    with make_env("A") as env:
        for nome, lug in (("PEQ", 2), ("GRA", 8)):
            env["rest.mesa"].create({"nome": nome, "lugares": lug})
        g = _grupo(env, "So grandes")
        _perm(env, g, "rest.mesa", r=1, w=1)
        env["acesso.regra"].create({"nome": "so mesas grandes", "model": "rest.mesa", "grupo_id": g.id,
                                    "dominio": '[["lugares", ">=", 6]]', "perm_write": False, "perm_create": False,
                                    "perm_unlink": False})
        ana = _usuario(env, "ana.rg")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (ana.id,))
        g.write({"usuario_ids": [ana.id]})
        e = _como(env, ana)
        nomes = {m.nome for m in e["rest.mesa"].search(Filter.TRUE)}
        assert "GRA" in nomes and "PEQ" not in nomes                    # a regra de leitura filtra
        e["rest.mesa"].search(Filter.eq("nome", "GRA")).write({"lugares": 9})   # a regra não vale para "alterar"
        env["acesso.regra"].create({"nome": "sem a GRA", "model": "rest.mesa", "dominio": '[["nome", "!=", "GRA"]]'})
        env["rest.mesa"].create({"nome": "GRB", "lugares": 7})
        assert {m.nome for m in _como(env, ana)["rest.mesa"].search(Filter.TRUE)} == {"GRB"}     # global soma (E) com a de grupo
        assert {"GRA", "PEQ", "GRB"} <= {m.nome for m in env["rest.mesa"].search(Filter.TRUE)}   # o sistema não é filtrado


def test_regra_quebrada_nunca_abre_o_acesso(make_env):
    with make_env("A") as env:
        env["rest.mesa"].create({"nome": "QB1", "lugares": 4})
        g = _grupo(env, "Quebrado")
        _perm(env, g, "rest.mesa", r=1)
        env.conn.execute("INSERT INTO acesso_regra (id, nome, model, grupo_id, dominio) VALUES (%s,'x','rest.mesa',%s,'isto nao e json')",
                         (uuid7(), g.id))
        ana = _usuario(env, "ana.qb")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (ana.id,))
        g.write({"usuario_ids": [ana.id]})
        assert not _como(env, ana)["rest.mesa"].search(Filter.TRUE)     # fecha em vez de abrir


def test_so_administrador_mexe_nos_acessos_e_dados_validos(make_env):
    with make_env("A") as env:
        ana = _usuario(env, "ana.so")
        with pytest.raises(AccessError, match="administradores"):
            _como(env, ana)["acesso.grupo"].create({"nome": "Meu", "categoria": "x"})
        g = _grupo(env, "Valida")
        with pytest.raises(ValueError, match="não existe"):
            _perm(env, g, "nao.existe", r=1)
        with pytest.raises(ValueError, match="Filtro"):
            env["acesso.regra"].create({"nome": "r", "model": "rest.mesa", "dominio": '[["campo_que_nao_existe", "=", 1]]'})


def test_aplicativo_aparece_so_para_quem_esta_no_grupo(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Usuário", categoria="appteste")
        _grupo(env, "Outro", categoria="appteste")
        ana, bia = _usuario(env, "ana.ap"), _usuario(env, "bia.ap")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", ([ana.id, bia.id],))
        g.write({"usuario_ids": [ana.id]})

        def ver(uid, app="appteste"):
            return Acesso(types.SimpleNamespace(conn=env.conn, user_id=uid)).app_visivel(app)

        assert ver(ana.id) and not ver(bia.id)
        assert ver(None)                                                # o sistema vê tudo
        assert ver(bia.id, "aplicativo_sem_grupos")                     # aplicativo sem grupos cadastrados fica aberto


def test_usuario_novo_entra_nos_grupos_padrao(make_env):
    with make_env("A") as env:
        g = _grupo(env, "Padrão", categoria="padraoteste", padrao=True)
        _grupo(env, "Nao padrão", categoria="padraoteste")
        u = _usuario(env, "novo.pd")
        ids = {r[0] for r in env.conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))}
        assert g.id in ids


def test_papeis_do_restaurante(make_env):
    from mooduo.addons.mooduo_settings import acesso_padrao as P

    with make_env("A") as env:
        P.garantir(env.conn, [("restaurante", "Restaurante")])
        assert P.garantir(env.conn, [("restaurante", "Restaurante")])["grupos"] == 0     # repetir não refaz o que o admin ajustou
        nomes = {r[0] for r in env.conn.execute("SELECT nome FROM acesso_grupo WHERE categoria='restaurante'")}
        assert {"Usuário", "Administrador", "Garçom", "Cozinha", "Caixa", "Gerente"} <= nomes

        def gid(n):
            return env.conn.execute("SELECT id FROM acesso_grupo WHERE categoria='restaurante' AND nome=%s", (n,)).fetchone()[0]

        garcom, cozinha, caixa = _usuario(env, "gar.rt"), _usuario(env, "coz.rt"), _usuario(env, "cx.rt")
        for u, n in ((garcom, "Garçom"), (cozinha, "Cozinha"), (caixa, "Caixa")):
            env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))      # só o papel, sem o Usuário padrão
            env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (gid(n), u.id))
        env["rest.mesa"].create({"nome": "RT1", "lugares": 4})
        eg, ec, ex = _como(env, garcom), _como(env, cozinha), _como(env, caixa)
        mesa = eg["rest.mesa"].search(Filter.eq("nome", "RT1"))
        eg["rest.comanda"].create({"tipo": "salao", "mesa_id": mesa.id})                         # garçom abre comanda
        with pytest.raises(AccessError):
            eg["rest.pagamento"].search(Filter.TRUE)                                             # mas não vê pagamentos
        with pytest.raises(AccessError):
            ec["rest.comanda"].create({"tipo": "salao"})                                         # cozinha não abre comanda
        ec["rest.comanda_item"].search(Filter.TRUE)                                              # e acompanha os itens
        ex["rest.pagamento"].search(Filter.TRUE)                                                 # caixa vê pagamentos


def test_mensagem_amigavel_de_permissao():
    from mooduo.web.app import friendly_error

    texto = "Você não tem permissão para criar mesa. Peça ao administrador o acesso."
    assert friendly_error(AccessError(texto)) == texto


def test_telas_de_grupos_e_usuario():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        h = c.get("/configuracoes/grupos")
        assert h.status_code == 200 and "Grupos de acesso" in h.text
        assert c.get("/configuracoes/grupos/novo").status_code == 200
        u = c.get("/configuracoes/usuarios/novo")
        assert u.status_code == 200 and "grupo_ids" in u.text


def test_pagina_de_acessos_do_usuario_salva_nivel_e_papeis():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        with db.init_pool().connection() as conn:
            uid = conn.execute("SELECT id FROM core_user WHERE login = 'ana'").fetchone()[0]
            antes = {r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))}
            gar = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='restaurante' AND nome='Garçom'").fetchone()[0]
            adm_v = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Administrador'").fetchone()[0]
            from mooduo.web.grupos_web import _apps
            apps = _apps(conn)
            exibidos = {n["id"] for a in apps for n in a["niveis"] + a["papeis"]}
            dados = {"nivel-" + a["chave"]: "" for a in apps}
        try:
            h = c.get(f"/configuracoes/usuarios/{uid}/acessos")
            assert h.status_code == 200 and "Acessos" in h.text and "nivel-vendas" in h.text and "papel-restaurante" in h.text
            dados.update({"nivel-vendas": str(adm_v), "papel-restaurante": str(gar)})
            r = c.post(f"/configuracoes/usuarios/{uid}/acessos", data=dados, follow_redirects=False)
            assert r.status_code == 303
            with db.init_pool().connection() as conn:
                depois = {r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))}
            assert depois == {adm_v, gar} | (antes - exibidos)  # limpar somente os aplicativos exibidos
        finally:
            with db.init_pool().connection() as conn:
                with conn.transaction():
                    conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))
                    for g in antes:
                        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g, uid))


def test_menus_do_usuario_seguem_os_grupos(make_env):
    from mooduo.web.app import APPS, _restringir_apps

    with make_env("A") as env:
        ana = _usuario(env, "ana.mn")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (ana.id,))
        g = env.conn.execute("SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Usuário'").fetchone()
        if g:
            env.conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g[0], ana.id))
        todos = [a for a in APPS if a["key"] in ("vendas", "compras")]
        vistos = {a["key"] for a in _restringir_apps(env.conn, ana.id, todos)}
        if g:
            assert "vendas" in vistos and "compras" not in vistos
        assert {a["key"] for a in _restringir_apps(env.conn, None, todos)} == {"vendas", "compras"}      # sistema e admin: tudo


def test_efeitos_automaticos_rodam_como_o_sistema(make_env):
    """Salvar um produto atualiza o prato ligado a ele, mesmo para quem não pode ver os pratos."""
    with make_env("A") as env:
        produto = env["core.produto"].create({"sku": "SIS-1", "nome": "Prato sistema", "preco_base": "10"})
        item = env["rest.item"].create({"produto_id": produto.id})
        g = _grupo(env, "So pratos")
        _perm(env, g, "rest.item", r=1)                                  # só o grupo "So pratos" vê os pratos
        ana = _usuario(env, "ana.sis")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (ana.id,))
        e = _como(env, ana)
        with pytest.raises(AccessError):
            e["rest.item"].search(Filter.TRUE)                           # ela mesma não vê os pratos
        e["core.produto"].browse([produto.id]).write({"nome": "Prato sistema 2", "preco_base": "12"})
        novo = env["rest.item"].browse([item.id])
        assert novo.nome == "Prato sistema 2" and str(novo.preco) == "12.00"     # o gancho do sistema atualizou o prato



def test_apps_de_acesso_so_aplicativos_instalados(make_env, monkeypatch):
    from mooduo.web import app as A
    from mooduo.web.grupos_web import _apps

    with make_env("A") as env:
        assert env.conn.execute("SELECT 1 FROM acesso_grupo WHERE categoria='restaurante'").fetchone()
        monkeypatch.setattr(A, "installed_modules", lambda conn: {"mooduo_fatura"})
        chaves = {a["chave"] for a in _apps(env.conn)}
        assert "vendas" in chaves and "compras" in chaves
        assert "restaurante" not in chaves and "fiscal" not in chaves


def test_acessos_preservam_grupos_ocultos_e_formulario_antigo(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web import grupos_web as G
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        with db.init_pool().connection() as conn, conn.transaction():
            uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
            antes = {r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))}
            oculto, outro = [conn.execute(
                "SELECT id FROM acesso_grupo WHERE categoria=%s AND nome='Usuário'", (cat,)).fetchone()[0]
                             for cat in ("restaurante", "compras")]
            for gid in (oculto, outro):
                conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                             (gid, uid))
            guardados = {r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))}
            nivel_vendas = {n["id"] for a in G._apps(conn) if a["chave"] == "vendas"
                            for n in a["niveis"] + a["papeis"]}
        original = G._apps
        monkeypatch.setattr(G, "_apps", lambda conn: [a for a in original(conn) if a["chave"] != "restaurante"])
        try:
            # Restaurante oculto. Compras instalada depois de abrir o form: rádio ausente.
            h = c.get(f"/configuracoes/usuarios/{uid}/acessos")
            assert h.status_code == 200 and "nivel-restaurante" not in h.text and "nivel-compras" in h.text
            r = c.post(f"/configuracoes/usuarios/{uid}/acessos",
                       data={"nivel-vendas": "", "nivel-restaurante": ""}, follow_redirects=False)
            assert r.status_code == 303
            with db.init_pool().connection() as conn:
                depois = {r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))}
            assert oculto in depois and outro in depois
            assert depois == guardados - nivel_vendas
        finally:
            with db.init_pool().connection() as conn, conn.transaction():
                conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
                for gid in antes:
                    conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (gid, uid))
