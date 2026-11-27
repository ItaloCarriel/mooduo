"""Configurações › Técnico (Modelos, Campos, Regras de registro, Direitos de acesso), como no Odoo."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_studio import models as S
from mooduo.addons.mooduo_studio import tecnico as T
from mooduo.orm import AccessError, Environment, registry


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)


def _bruno(env):
    uid = env.conn.execute("SELECT id FROM core_user WHERE login='bruno'").fetchone()[0]
    return Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                       node_id=env.node_id, node_tag=env.node_tag)


def _modulo(env, name="mooduo_x_tec"):
    return S.create_module(env, name=name, display_name="Técnico teste", depends=["mooduo_core"])


def test_registro_mostra_todos_os_modelos(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo")
        items = {x["model"]: x for x in T.all_models(env.conn)}
        assert set(items) == set(registry.keys())                    # todos: núcleo, configurações, catálogo, Studio
        assert items["core.produto"]["kind_label"] == "Objeto de base" and items["core.produto"]["module"] == "mooduo_core"
        assert items["settings.value"]["module"] == "mooduo_settings"
        assert any(k.startswith("catalogo.") for k in items)
        v = items["x_veiculo"]
        assert v["kind_label"] == "Objeto personalizado" and v["module"] == m and v["label"] == "Veículo"
        assert v["order"] == "x_name" and v["accepts_fields"]
        assert not items["core.company"]["accepts_fields"]
        ids = [x["id"] for x in T.all_models(env.conn)]
        assert ids == sorted(ids) and len(set(ids)) == len(ids)
        achados = [x["model"] for x in T.search_models(env.conn, "veíc")]
        assert "x_veiculo" in achados    # frete.veiculo e svc.veiculo também casam
        assert all("produto" in x["model"] or "produto" in x["label"].lower() or "produto" in x["module"]
                   for x in T.search_models(env.conn, "produto"))


def test_campos_direitos_e_regras(make_env):
    with make_env("A") as env:
        flds = {f["name"]: f for f in T.fields(env.conn, "core.produto")}
        assert flds["nome"]["kind_label"] == "Campo de base" and flds["nome"]["required"] and flds["nome"]["store"]
        assert flds["company_id"]["relation"] == "core.company" and flds["company_id"]["ondelete"]
        assert "password_hash" not in {f["name"] for f in T.fields(env.conn, "core.user")}
        regras = T.record_rules(env.conn, "core.produto")
        assert any(r["source"] == "ORM" and "compartilhado_com" in r["domain"] for r in regras)
        assert any(r["source"] == "Banco (RLS)" and "mooduo_allowed_companies" in r["domain"] for r in regras)
        assert any("company_id" in r["domain"] for r in T.record_rules(env.conn, "core.parceiro"))
        user = {r["group"]: r for r in T.access_rights("core.user")}
        assert not user["usuario"]["read"] and user["admin"]["write"]
        prod = {r["group"]: r for r in T.access_rights("core.produto")}
        assert prod["usuario"]["create"] and prod["usuario"]["unlink_label"] == "Arquivar"
        assert len(T.all_rights()) == 2 * len(registry.keys())
        assert any(r["model"] == "core.produto" for r in T.all_rules(env.conn))


def test_editar_campo_personalizado(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        fid = S.add_field(env, module=m, model="core.produto", label="Cor", ttype="char")
        T.update_field(env, fid, label="Cor da caixa", help="Ex.: azul", required=True, indexed=True)
        f = registry.get("core.produto")._fields["x_cor"]
        assert f.string == "Cor da caixa" and f.help == "Ex.: azul" and f.required and f.index
        idx = env.conn.execute("SELECT 1 FROM pg_indexes WHERE indexname='core_produto_x_cor_idx'").fetchone()
        assert idx
        T.update_field(env, fid, indexed=False)
        assert not env.conn.execute("SELECT 1 FROM pg_indexes WHERE indexname='core_produto_x_cor_idx'").fetchone()
        with pytest.raises(S.StudioError, match="rótulo"):
            T.update_field(env, fid, label="  ")
        cid = S.add_field(env, module=m, model="core.produto", label="Preço promo", ttype="float",
                          compute="record.preco_base * 0.9", depends="preco_base")
        T.update_field(env, cid, compute="record.preco_base * 0.8")
        assert T.get_field(env.conn, "core.produto", "x_preco_promo")["compute"] == "record.preco_base * 0.8"
        with pytest.raises(S.StudioError, match="Cálculo inválido"):
            T.update_field(env, cid, compute="__import__('os')")
        with pytest.raises(S.StudioError, match="não existe"):
            T.update_field(env, cid, depends="campo_que_nao_existe")
        with pytest.raises(AccessError):
            T.update_field(_bruno(env), fid, label="X")
        assert "campo alterado" in {r[0] for r in env.conn.execute("SELECT action FROM studio_audit")}


def test_rotulo_e_ajuda_de_campo_de_base(make_env):
    with make_env("A") as env:
        f = registry.get("core.produto")._fields["nome"]
        orig = (f.string, f.help)
        T.set_field_override(env, "core.produto", "nome", label="Descrição do produto", help="Como aparece no cupom")
        assert (f.string, f.help) == ("Descrição do produto", "Como aparece no cupom")
        assert T.get_field(env.conn, "core.produto", "nome")["overridden"]
        T.set_field_override(env, "core.produto", "nome", label="", help=orig[1])   # vazio volta ao texto do código
        assert (f.string, f.help) == orig
        assert not env.conn.execute("SELECT 1 FROM studio_field_override").fetchone()
        with pytest.raises(AccessError):
            T.set_field_override(_bruno(env), "core.produto", "nome", label="X", help="")
        m = _modulo(env)
        S.add_field(env, module=m, model="core.produto", label="Cor", ttype="char")
        with pytest.raises(S.StudioError, match="personalizado"):
            T.set_field_override(env, "core.produto", "x_cor", label="Y", help="")
    assert registry.get("core.produto")._fields["nome"].string == orig[0]


def test_grade_de_campos(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        S.create_model(env, module=m, label="Veículo")
        res = T.save_grid(env, "x_veiculo", [
            {"new": True, "name": "x_placa", "label": "Placa", "ttype": "char", "required": True},
            {"new": True, "name": "", "label": "", "ttype": "char"},                    # linha em branco
            {"name": "x_name", "label": "Apelido"},                                      # rótulo de base
        ])
        assert res == {"criados": 1, "alterados": 1, "removidos": 0}
        flds = {f["name"]: f for f in T.fields(env.conn, "x_veiculo")}
        assert flds["x_placa"]["custom"] and flds["x_placa"]["required"] and flds["x_name"]["label"] == "Apelido"
        T.save_grid(env, "x_veiculo", [{"name": "x_placa", "label": "Placa", "indexed": True}])
        assert T.get_field(env.conn, "x_veiculo", "x_placa")["indexed"]
        assert not T.get_field(env.conn, "x_veiculo", "x_placa")["required"]
        res = T.save_grid(env, "x_veiculo", [{"name": "x_placa", "delete": True}])
        assert res["removidos"] == 1 and T.get_field(env.conn, "x_veiculo", "x_placa") is None
        with pytest.raises(S.StudioError, match="campo de base"):
            T.save_grid(env, "x_veiculo", [{"name": "x_name", "delete": True}])
        # sem módulo escolhido, o campo novo vai para o módulo padrão "Personalizações"
        T.save_grid(env, "core.produto", [{"new": True, "name": "x_sem_modulo", "label": "Sem módulo", "ttype": "char"}])
        assert T.get_field(env.conn, "core.produto", "x_sem_modulo")["module"] == S.DEFAULT_MODULE
        T.save_grid(env, "core.produto", [{"new": True, "name": "x_peso", "label": "Peso", "ttype": "float"}], module=m)
        assert "x_peso" in registry.get("core.produto")._fields


def test_criar_um_menu(make_env):
    with make_env("A") as env:
        m = _modulo(env)
        env.conn.execute("UPDATE studio_module SET application = false WHERE name=%s", (m,))
        S.create_model(env, module=m, label="Contrato")
        from mooduo.web.app import custom_apps

        assert not any(a["key"] == m for a in custom_apps(env.conn))
        assert T.create_menu(env, "x_contrato") == "/x/x_contrato"
        assert any(a["key"] == m and a["href"] == "/x/x_contrato" for a in custom_apps(env.conn))
        with pytest.raises(S.StudioError, match="já têm menu"):
            T.create_menu(env, "core.produto")


# --------------------------------------------------------------------------- telas
@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _cleanup(conn):
    with conn.transaction():
        env = Environment(conn, user_id=None, company_id=None, company_ids=[], node_id=None, node_tag=None)
        conn.execute("DELETE FROM studio_field_override")
        for (name,) in conn.execute("SELECT name FROM studio_module WHERE name LIKE 'mooduo_x_tectela%'").fetchall():
            S.uninstall_module(env, name)
            for t in ("studio_view", "studio_action", "studio_field", "studio_model", "studio_migration"):
                conn.execute(f"DELETE FROM {t} WHERE module=%s", (name,))
            conn.execute("DELETE FROM mooduo_module_state WHERE name=%s", (name,))
            conn.execute("DELETE FROM studio_module WHERE name=%s", (name,))
        S._bump(conn)


def test_telas_do_tecnico(web, conn):
    try:
        web.post("/login", data={"login": "bruno", "senha": "mooduo"})
        cfg = web.get("/configuracoes").text
        assert "Configurações Gerais" in cfg and ">Técnico" not in cfg and "Usuários e Empresas" not in cfg
        r = web.get("/configuracoes/tecnico/modelos")
        assert r.url.path == "/configuracoes" and "Só desenvolvedores" in r.text
        web.get("/logout")
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        cfg = web.get("/configuracoes").text
        for menu in ("Configurações Gerais", "Usuários e Empresas", "Técnico", "Modelos", "Campos", "Regras de registro",
                     "Direitos de acesso", "Ações do servidor", "Módulos (Apps)", "Auditoria"):
            assert menu in cfg
        lst = web.get("/configuracoes/tecnico/modelos").text
        n = len(registry.keys())
        assert f"<b>1-{min(n, 80)}</b> / {n}" in lst and "Objeto de base" in lst and ">Novo<" in lst
        assert "Descrição do modelo" in lst and "core.produto" in lst
        assert web.get("/studio/modelos").url.path == "/configuracoes/tecnico/modelos"
        busca = web.get("/configuracoes/tecnico/modelos?q=empresa").text
        assert "core.company" in busca and "core.produto\n" not in busca
        page = web.get("/configuracoes/tecnico/modelos/core.produto").text
        for t in ("Campos", "Direitos de acesso", "Regras de registro", "Visualizações", "Nome do campo", "Somente leitura",
                  "Armazenado", "Indexado", "Modelo relacionado", "Adicionar uma linha", "Criar um menu", "Em aplicativos",
                  "mooduo_allowed_companies"):
            assert t in page, t
        modal = web.get("/configuracoes/tecnico/modelos/core.produto/campos/nome?modal=1").text
        assert "Abrir: Campos" in modal and "<html" not in modal and "Como definir um campo calculado" in modal
        assert "<b>rótulo</b>, <b>ajuda</b>, <b>obrigatório</b>" in modal and "Ao excluir" in modal and "Domínio" in modal
        cheio = web.get("/configuracoes/tecnico/modelos/core.produto/campos/nome").text
        assert "<html" in cheio and "Abrir: Campos" in cheio
        r = web.post("/configuracoes/tecnico/modelos/core.produto/campos/sku",
                     data={"label": "Código de referência", "help": "Aparece no cupom"})
        assert "Campo Código de referência salvo" in r.text
        assert 'value="Código de referência"' in r.text
        from mooduo.web.renderer import field_meta

        assert field_meta(registry.get("core.produto"), "sku").string == "Código de referência"   # telas usam o novo
        # módulo para os campos novos + grade
        web.post("/studio/modulos/novo", data={"__passo": "1", "__ir": "concluir", "display_name": "Tec Tela",
                                               "name": "mooduo_x_tectela", "icon": "send", "color": "#2F5BD3",
                                               "__has_depends": "1", "__has_install": "1", "install": "1"})
        assert web.get("/configuracoes/tecnico/modelos/novo").url.path == "/studio/modelos/novo"
        idx = page.count('name="l.') and len(re.findall(r'name="l\.\d+\.name"', page))
        r = web.post("/configuracoes/tecnico/modelos/core.produto/campos",
                     data={"module": "mooduo_x_tectela", f"l.{idx}.new": "1", f"l.{idx}.name": "x_garantia",
                           f"l.{idx}.label": "Garantia (meses)", f"l.{idx}.ttype": "integer"})
        assert "Campos salvos: 1 criado(s)" in r.text and "x_garantia" in r.text
        r = web.post("/configuracoes/tecnico/modelos/core.produto/campos",
                     data={"module": "mooduo_x_tectela", f"l.{idx}.new": "1", f"l.{idx}.name": "x_garantia",
                           f"l.{idx}.label": "Outra", f"l.{idx}.ttype": "char"})
        assert "Não foi salvo" in r.text and "já tem um campo x_garantia" in r.text
        modal = web.get("/configuracoes/tecnico/modelos/core.produto/campos/x_garantia?modal=1").text
        assert "Campo personalizado" in modal and "só o <b>rótulo</b>" not in modal
        r = web.post("/configuracoes/tecnico/modelos/core.produto/campos/x_garantia",
                     data={"label": "Garantia", "help": "", "required": "1"})
        assert "Campo Garantia salvo" in r.text
        assert T.get_field(conn, "core.produto", "x_garantia")["required"]
        r = web.post("/studio/modelos/novo", data={"__passo": "1", "__ir": "concluir", "module": "mooduo_x_tectela",
                                                   "label": "Moto", "scope": "empresa"})
        page = web.get("/configuracoes/tecnico/modelos/x_moto").text
        assert "Objeto personalizado" in page and "Abrir o menu" in page                # módulo já é aplicativo
        conn.execute("UPDATE studio_module SET application=false WHERE name='mooduo_x_tectela'")
        conn.commit()
        assert "Criar um menu" in web.get("/configuracoes/tecnico/modelos/x_moto").text
        r = web.post("/configuracoes/tecnico/modelos/x_moto/menu")
        assert r.url.path == "/x/x_moto" and "Menu criado" in r.text
        for url, txt in (("/configuracoes/tecnico/campos?q=x_garantia", "x_garantia"),
                         ("/configuracoes/tecnico/regras?q=core.produto", "Banco (RLS)"),
                         ("/configuracoes/tecnico/direitos?q=core.user", "Usuário interno")):
            assert txt in web.get(url).text
        assert ">Técnico" in web.get("/studio/visoes").text                       # Studio mora em Configurações › Técnico
    finally:
        conn.rollback()
        _cleanup(conn)
        S.load(conn)
