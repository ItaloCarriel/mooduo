"""Studio: módulos de dados, campos (DDL, cálculo, relacionado), sandbox, visões, renderizador e ações."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_studio import actions as A
from mooduo.addons.mooduo_studio import automacao as AU
from mooduo.addons.mooduo_studio import models as S
from mooduo.orm import AccessError, Environment, registry
from mooduo.orm.safe_eval import SandboxError, safe_eval, safe_exec


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    """Cada teste desfaz a transação: o registro do processo volta a refletir o banco."""
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)
    A._cache["rows"] = None


def _module(env, name="mooduo_x_frota", **kw):
    return S.create_module(env, name=name, display_name=kw.pop("display_name", "Frota"), **kw)


def _cols(env, table):
    return {r[0] for r in env.conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name=%s", (table,))}


def _produto(env, sku, **vals):
    return env["core.produto"].create({"nome": vals.pop("nome", sku), "sku": sku, **vals})


# --------------------------------------------------------------------------- ciclo de vida
def test_ciclo_de_vida_do_modulo(make_env):
    with make_env("A") as env:
        name = _module(env, depends=["mooduo_core"])
        assert name == "mooduo_x_frota" and name in S.installed_set(env.conn)
        model = S.create_model(env, module=name, label="Veículo")
        assert model == "x_veiculo" and model in registry
        assert {"id", "company_id", "x_name", "sync_status", "version"} <= _cols(env, "x_veiculo")
        rls = env.conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname='x_veiculo'").fetchone()
        assert rls == (True, True)
        S.add_field(env, module=name, model=model, label="Placa", ttype="char", required=True, indexed=True)
        S.add_field(env, module=name, model="core.produto", label="Cor", ttype="selection", selection="azul;Azul\nverde;Verde")
        assert "x_placa" in _cols(env, "x_veiculo") and "x_cor" in _cols(env, "core_produto")
        # aparece na tela inicial (app) e no YAML exportado
        from mooduo.web.app import custom_apps

        assert any(a["key"] == name and a["href"] == "/x/x_veiculo" for a in custom_apps(env.conn))
        y = S.export_yaml(env.conn, name)
        assert "name: mooduo_x_frota" in y and "x_placa" in y and "x_veiculo" in y
        assert S.data_manifests(env.conn)[name].depends
        # desinstalar apaga tabelas e colunas; reinstalar recria
        assert S.uninstall_module(env, name) == [name]
        assert "x_veiculo" not in registry and "x_cor" not in registry.get("core.produto")._fields
        assert env.conn.execute("SELECT to_regclass('x_veiculo')").fetchone()[0] is None
        assert "x_cor" not in _cols(env, "core_produto")
        S.install_module(env, name)
        assert "x_veiculo" in registry and "x_cor" in _cols(env, "core_produto")
        migs = env.conn.execute("SELECT direction, count(*) FROM studio_migration WHERE module=%s GROUP BY 1",
                                (name,)).fetchall()
        assert dict(migs)["up"] >= 4 and dict(migs)["down"] >= 2
        acts = [r[0] for r in env.conn.execute("SELECT action FROM studio_audit ORDER BY id")]
        assert {"módulo criado", "modelo criado", "campo criado", "módulo desinstalado", "módulo instalado"} <= set(acts)


def test_modulo_dependente_e_validacoes(make_env):
    with make_env("A") as env:
        base = _module(env)
        S.create_model(env, module=base, label="Veículo")
        dep = _module(env, name="mooduo_x_manut", display_name="Manutenção", depends=[base])
        S.add_field(env, module=dep, model="x_veiculo", label="Km", ttype="integer")
        with pytest.raises(S.StudioError, match="depender"):
            other = _module(env, name="mooduo_x_solto", display_name="Solto")
            S.add_field(env, module=other, model="x_veiculo", label="Erro", ttype="char")
        with pytest.raises(S.StudioError, match="Nome técnico"):
            _module(env, name="mooduo_x_A!")
        with pytest.raises(S.StudioError):
            S.add_field(env, module=base, model="x_veiculo", label="Km", name="x_placa_", ttype="tipo_que_nao_existe")
        # desinstalar a base leva junto quem depende dela
        assert S.uninstall_module(env, base) == [dep, base]
        assert "x_km" not in _cols(env, "x_veiculo")


def test_somente_administrador(make_env, conn):
    bruno = conn.execute("SELECT id FROM core_user WHERE login='bruno'").fetchone()[0]
    with make_env("A") as env:
        env2 = Environment(env.conn, user_id=bruno, company_id=env.company_id, company_ids=env.company_ids,
                           node_id=env.node_id, node_tag=env.node_tag)
        with pytest.raises(AccessError):
            S.create_module(env2, name="mooduo_x_nao", display_name="Não")


# --------------------------------------------------------------------------- campos
def test_campos_calculados_relacionados_e_por_empresa(make_env, companies):
    with make_env("A", "AB") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Margem", ttype="float", default="0,25")
        S.add_field(env, module=m, model="core.produto", label="Preço sugerido", ttype="monetary",
                    compute="record.preco_base * (1 + (record.x_margem or 0))", depends="preco_base, x_margem", store=True)
        S.add_field(env, module=m, model="core.produto", label="Nome em caixa alta", ttype="char",
                    compute="(record.nome or '').upper()", store=False)
        S.add_field(env, module=m, model="core.produto", label="Estoque mínimo", ttype="integer", company_dependent=True)
        cols = _cols(env, "core_produto")
        assert "x_preco_sugerido" in cols and "x_nome_em_caixa_alta" not in cols
        p = _produto(env, "CALC-1", nome="Café", preco_base="10.00")
        assert float(p.x_margem) == 0.25 and str(p.x_preco_sugerido) == "12.50"
        assert p.x_nome_em_caixa_alta == "CAFÉ"
        p.write({"preco_base": "20.00"})
        stored = env.conn.execute("SELECT x_preco_sugerido FROM core_produto WHERE id=%s", (p.id,)).fetchone()[0]
        assert str(stored) == "25.00"
        with pytest.raises(Exception):
            p.write({"x_preco_sugerido": 1})  # calculado = somente leitura
        p.write({"x_margem": 0.5})
        assert str(env["core.produto"].browse([p.id]).x_preco_sugerido) == "30.00"


def test_valor_por_empresa_e_relacionado(make_env, companies):
    with make_env("A", "AB") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Estoque mínimo", ttype="integer", company_dependent=True)
        p = _produto(env, "CD-1", shared=True)
        p.write({"x_estoque_minimo": 5})
        raw = env.conn.execute("SELECT x_estoque_minimo FROM core_produto WHERE id=%s", (p.id,)).fetchone()[0]
        assert raw == {str(companies["A"]): 5}
        envB = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["A"], companies["B"]],
                           node_id=env.node_id, node_tag=env.node_tag)
        envB.apply_db_context()
        pb = envB["core.produto"].browse([p.id])
        assert pb.x_estoque_minimo in (None, 0)
        pb.write({"x_estoque_minimo": 9})
        assert envB["core.produto"].browse([p.id]).x_estoque_minimo == 9
        env.apply_db_context()
        assert env["core.produto"].browse([p.id]).x_estoque_minimo == 5
        # relacionado através de many2one, guardado e recalculado quando a origem muda
        S.add_field(env, module=m, model="core.produto", label="Fornecedor", ttype="many2one", relation="core.parceiro")
        S.add_field(env, module=m, model="core.produto", label="Telefone do fornecedor", related="x_fornecedor.telefone",
                    store=True)
        forn = env["core.parceiro"].create({"nome": "Fornecedor Um", "telefone": "92 3333-0000"})
        p2 = _produto(env, "REL-1", x_fornecedor=forn.id)
        assert p2.x_telefone_do_fornecedor == "92 3333-0000"
        forn.write({"telefone": "92 4444-0000"})
        assert env["core.produto"].browse([p2.id]).x_telefone_do_fornecedor == "92 4444-0000"


def test_selecao_many2many_one2many_e_obrigatorio(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.create_model(env, module=m, label="Veículo")
        S.add_field(env, module=m, model="x_veiculo", label="Combustível", ttype="selection", selection="gas;Gasolina\neta;Etanol",
                    required=True)
        S.add_field(env, module=m, model="x_veiculo", label="Motorista", ttype="many2one", relation="core.parceiro")
        S.add_field(env, module=m, model="x_veiculo", label="Produtos", ttype="many2many", relation="core.produto")
        S.add_field(env, module=m, model="core.parceiro", label="Veículos", ttype="one2many", relation="x_veiculo",
                    inverse="x_motorista")
        with pytest.raises(ValueError, match="Combustível"):
            env["x_veiculo"].create({"x_name": "Sem combustível"})
        with pytest.raises(ValueError):
            env["x_veiculo"].create({"x_name": "Diesel", "x_combustivel": "diesel"})
        mot = env["core.parceiro"].create({"nome": "Motorista"})
        p1, p2 = _produto(env, "M2M-1"), _produto(env, "M2M-2")
        v = env["x_veiculo"].create({"x_name": "Van", "x_combustivel": "gas", "x_motorista": mot.id,
                                     "x_produtos": [p1.id, p2.id]})
        ids = lambda x: sorted(str(getattr(i, "id", i)) for i in (x.ids if hasattr(x, "ids") else x))  # noqa: E731
        assert ids(v.x_produtos) == sorted(map(str, [p1.id, p2.id]))
        v.write({"x_produtos": [p1.id]})
        assert ids(env["x_veiculo"].browse([v.id]).x_produtos) == [str(p1.id)]
        assert ids(env["core.parceiro"].browse([mot.id]).x_veiculos) == [str(v.id)]


def test_remover_campo_em_uso(make_env):
    with make_env("A") as env:
        m = _module(env)
        fid = S.add_field(env, module=m, model="core.produto", label="Base", ttype="float")
        S.add_field(env, module=m, model="core.produto", label="Dobro", ttype="float", compute="(record.x_base or 0) * 2",
                    depends="x_base", store=True)
        with pytest.raises(S.StudioError, match="usado"):
            S.remove_field(env, fid)


def test_isolamento_por_empresa_nos_modelos_do_studio(make_env, companies):
    with make_env("A") as env:
        m = _module(env)
        S.create_model(env, module=m, label="Veículo")
        va = env["x_veiculo"].create({"x_name": "Carro da A"})
        assert va._records[0]["company_id"] == companies["A"]
        envB = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                           node_id=env.node_id, node_tag=env.node_tag)
        envB.apply_db_context()
        assert envB["x_veiculo"].search_count() == 0  # RLS: a B não enxerga
        vb = envB["x_veiculo"].create({"x_name": "Carro da B"})
        assert envB["x_veiculo"].search_count() == 1
        env.apply_db_context()
        assert [r.x_name for r in env["x_veiculo"].search()] == ["Carro da A"]
        n = env.conn.execute("SELECT count(*) FROM x_veiculo").fetchone()[0]
        assert n == 1 and vb.id
        # outbox: cada registro gera evento para a nuvem
        ev = env.conn.execute("SELECT count(*) FROM sync_outbox WHERE aggregate_id=%s", (va.id,)).fetchone()[0]
        assert ev >= 1


# --------------------------------------------------------------------------- sandbox
ESCAPES = [
    "().__class__", "().__class__.__bases__[0].__subclasses__()", "__import__('os')", "getattr(record, '_records')",
    "'{0.__class__}'.format(1)", "type(1)", "open('/etc/passwd')", "str.mro()", "(lambda: 1)()", "record._records",
    "record.env.conn", "env['core.user'].search()", "env['core.user'].search()[0].password_hash", "eval('1')",
    "exec('x=1')", "globals()", "locals()", "vars()", "compile('1','','eval')", "[].__class__.__mro__",
    "2**10**10", "'a'*10**9", "list(range(10**9))", "'x'.ljust(10**9)", "f'{1:>{10**9}}'", "'x'.replace('', 'y'*10**6)",
]


@pytest.mark.parametrize("expr", ESCAPES)
def test_sandbox_bloqueia_fugas(expr, make_env):
    with make_env("A") as env:
        from mooduo.orm.safe_api import names_for

        p = _produto(env, "SBX-" + uuid.uuid4().hex[:6])
        with pytest.raises((SandboxError, AccessError, KeyError)):
            safe_eval(expr, names_for(env, p, writable=False))


@pytest.mark.parametrize("code", [
    "import os", "while True:\n    pass", "x = []\nfor i in range(100):\n    x.extend(x + [1] * 1000)",
    "n = 3\nfor i in range(30):\n    n = n * n", "def f():\n    return 1", "class A:\n    pass",
    "try:\n    1/0\nexcept Exception:\n    pass", "with open('x') as f:\n    pass", "s = 'ab'\nfor i in range(40):\n    s = s + s",
])
def test_sandbox_bloqueia_codigo(code):
    with pytest.raises(SandboxError):
        safe_exec(code, {})


def test_sandbox_permite_o_basico():
    assert safe_eval("round(sum([1.5, 2.5]) * 2)", {}) == 8
    assert safe_eval("'a, b'.split(', ')", {}) == ["a", "b"]
    scope = safe_exec("t = 0\nfor i in range(5):\n    t += i\nr = max(t, 3)", {})
    assert scope["r"] == 10


def test_sandbox_records_somente_leitura_no_calculo(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Malicioso", ttype="char",
                    compute="record.write({'nome': 'hack'})", store=False)
        p = _produto(env, "RO-1", nome="Original")
        assert p.x_malicioso is None  # falhou dentro do sandbox
        assert env["core.produto"].browse([p.id]).nome == "Original"
        with pytest.raises(S.StudioError, match="Cálculo inválido"):
            S.add_field(env, module=m, model="core.produto", label="Ruim", ttype="char", compute="__import__('os')")


# --------------------------------------------------------------------------- visões
def test_heranca_de_visoes(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Cor", ttype="char")
        from mooduo.web.studio_web import add_field_to_view, save_view

        save_view(env, xml_id=f"{m}.produto_form_a", module=m, name="A", model="core.produto", vtype="form",
                  inherit="mooduo_core.produto_form", priority=20,
                  arch="""<data><xpath expr="//field[@name='sku']" position="after"><field name="x_cor"/></xpath>
                          <field name="uom" position="attributes"><attribute name="string">Unidade de venda</attribute></field>
                          <xpath expr="//field[@name='gtin']" position="before"><field name="cest" position="replace"/></xpath>
                          </data>""".replace('<field name="cest" position="replace"/>', ''))
        root, prim, exts = V.resolve(env.conn, "core.produto", "form")
        names = [e.get("name") for e in root.iter("field")]
        assert names[names.index("sku") + 1] == "x_cor"
        assert root.find(".//field[@name='uom']").get("string") == "Unidade de venda"
        assert prim.xml_id == "mooduo_core.produto_form" and sorted(e.xml_id for e in exts) == sorted(["mooduo_catalogo.produto_form", "mooduo_catalogo.produto_form_foto_categoria",
                                                                                                        "mooduo_petshop.produto_form_farmaco", f"{m}.produto_form_a"])  # petshop: sob demanda, instalado nos testes
        # replace e inside, e extensão de extensão (prioridade decide a ordem)
        save_view(env, xml_id=f"{m}.produto_form_b", module=m, name="B", model="core.produto", vtype="form",
                  inherit=f"{m}.produto_form_a", priority=30,
                  arch="""<data><field name="x_cor" position="replace"><field name="x_cor" string="Cor do produto"/></field>
                          <xpath expr="//group[@name='venda']" position="inside"><field name="ativo"/></xpath></data>""")
        root, _p, _e = V.resolve(env.conn, "core.produto", "form")
        assert root.find(".//field[@name='x_cor']").get("string") == "Cor do produto"
        assert root.find(".//group[@name='venda']/field[@name='ativo']") is not None
        # ajudante "adicionar campo"
        S.add_field(env, module=m, model="core.produto", label="Peso", ttype="float")
        xml = add_field_to_view(env, module=m, model="core.produto", vtype="list", field="x_peso", position="after", anchor="field:sku")
        root, _p, _e = V.resolve(env.conn, "core.produto", "list")
        cols = [c.get("name") for c in root if c.tag == "field"]
        assert cols[cols.index("sku") + 1] == "x_peso" and xml.endswith("_list_studio")
        add_field_to_view(env, module=m, model="core.produto", vtype="form", field="x_peso", position="inside", anchor="")
        root, _p, _e = V.resolve(env.conn, "core.produto", "form")
        assert root.find(".//group[@name='x_studio']/field[@name='x_peso']") is not None


@pytest.mark.parametrize("arch,msg", [
    ("<form><field name='nao_existe'/></form>", "não existe"),
    ("<form><button name='x' onclick='alert(1)'/></form>", ""),
    ("<form><script>alert(1)</script></form>", ""),
    ('<!DOCTYPE x [<!ENTITY e "x">]><form/>', ""),
    ("<form><field name='nome' invisible='__import__(\"os\")'/></form>", ""),
    ("<list><field name='nome'/></list>", "raiz"),
])
def test_validacao_de_visoes(arch, msg, make_env):
    with make_env("A") as env:
        with pytest.raises(V.ViewError, match=msg or None):
            V.validate_view(env.conn, model="core.produto", vtype="form", arch=arch)


def test_heranca_com_caminho_inexistente(make_env):
    with make_env("A") as env:
        with pytest.raises(V.ViewError, match="Não achei"):
            V.validate_view(env.conn, model="core.produto", vtype="form", inherit="mooduo_core.produto_form",
                            arch="<data><xpath expr=\"//field[@name='zzz']\" position='after'><field name='nome'/></xpath></data>")


# --------------------------------------------------------------------------- ações do servidor
def test_acoes_manuais_e_automaticas(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Revisado", ttype="boolean")
        S.add_field(env, module=m, model="core.produto", label="Contador", ttype="integer")
        S.add_field(env, module=m, model="core.produto", label="Nota", ttype="char")
        aid = A.save_action(env, module=m, name="Marcar revisado", model="core.produto", kind="atualizar",
                            assignments="x_revisado = True\nx_nota = 'ok ' + record.sku",
                            domain=A.parse_conditions([("preco_base", ">", "5")]))
        p1, p2 = _produto(env, "ACT-1", preco_base="10"), _produto(env, "ACT-2", preco_base="1")
        act = next(a for a in A.actions(env.conn) if a["id"] == aid)
        res = A.run_action(env, act, env["core.produto"].browse([p1.id, p2.id]), manual=True)
        assert res["n"] == 1
        assert env["core.produto"].browse([p1.id]).x_nota == "ok ACT-1"
        assert not env["core.produto"].browse([p2.id]).x_revisado
        assert act in A.bound_actions(env.conn, "core.produto")
        # código seguro com records gravável e log
        cid = A.save_action(env, module=m, name="Contar", model="core.produto", kind="codigo",
                            code="for r in records:\n    r.x_contador = (r.x_contador or 0) + 1\nlog('feito')")
        act = next(a for a in A.actions(env.conn) if a["id"] == cid)
        res = A.run_action(env, act, env["core.produto"].browse([p1.id, p2.id]), manual=True)
        assert res["log"] == ["feito"] and env["core.produto"].browse([p2.id]).x_contador == 1
        # criar registro em outro modelo
        kid = A.save_action(env, module=m, name="Criar cliente", model="core.produto", kind="criar",
                            target_model="core.parceiro", assignments="nome = 'Cliente de ' + record.nome")
        act = next(a for a in A.actions(env.conn) if a["id"] == kid)
        A.run_action(env, act, env["core.produto"].browse([p1.id]), manual=True)
        assert env["core.parceiro"].search_count(__import__("mooduo.orm", fromlist=["Filter"]).Filter.eq("nome", "Cliente de ACT-1")) == 1
        # enviar de novo para a nuvem
        before = env.conn.execute("SELECT count(*) FROM sync_outbox WHERE aggregate_id=%s", (p1.id,)).fetchone()[0]
        sid = A.save_action(env, module=m, name="Reenviar", model="core.produto", kind="enviar")
        act = next(a for a in A.actions(env.conn) if a["id"] == sid)
        A.run_action(env, act, env["core.produto"].browse([p1.id]), manual=True)
        after = env.conn.execute("SELECT count(*) FROM sync_outbox WHERE aggregate_id=%s", (p1.id,)).fetchone()[0]
        assert after == before + 1
        # automáticas: ao criar e ao alterar (com filtro)
        a_novo = A.save_action(env, module=m, name="Nota ao criar", model="core.produto", kind="atualizar",
                               binding=False, assignments="x_nota = 'novo'")
        a_caro = A.save_action(env, module=m, name="Caro", model="core.produto", kind="atualizar",
                               binding=False, assignments="x_nota = 'caro'")
        AU.save_automation(env, module=m, name="Nota ao criar", model="core.produto", trigger="ao_criar", action_ids=[a_novo])
        AU.save_automation(env, module=m, name="Caro", model="core.produto", trigger="ao_alterar", action_ids=[a_caro],
                           domain=[["preco_base", ">=", 100]])
        p3 = _produto(env, "ACT-3", preco_base="2")
        assert env["core.produto"].browse([p3.id]).x_nota == "novo"
        p3.write({"preco_base": "50"})
        assert env["core.produto"].browse([p3.id]).x_nota == "novo"
        p3.write({"preco_base": "150"})
        assert env["core.produto"].browse([p3.id]).x_nota == "caro"
        audits = [r[0] for r in env.conn.execute("SELECT target FROM studio_audit WHERE action='ação executada'")]
        assert "Marcar revisado" in audits and "Caro" in audits


def test_acao_que_dispara_a_si_mesma_nao_entra_em_ciclo(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Contador", ttype="integer")
        a_loop = A.save_action(env, module=m, name="Loop", model="core.produto", kind="atualizar", binding=False,
                               assignments="x_contador = (record.x_contador or 0) + 1")
        AU.save_automation(env, module=m, name="Loop", model="core.produto", trigger="ao_alterar", action_ids=[a_loop])
        p = _produto(env, "LOOP-1")
        p.write({"nome": "mudou"})
        assert env["core.produto"].browse([p.id]).x_contador == 1


def test_acao_com_codigo_malicioso(make_env):
    with make_env("A") as env:
        m = _module(env)
        with pytest.raises(S.StudioError):
            A.save_action(env, module=m, name="Mal", model="core.produto", kind="codigo", code="import os")
        with pytest.raises(S.StudioError):
            A.save_action(env, module=m, name="Usuários", model="core.user", kind="atualizar", assignments="nome = 'x'")
        aid = A.save_action(env, module=m, name="Ler usuários", model="core.produto", kind="codigo",
                            code="log(str(env['core.user'].search_count()))")
        act = next(a for a in A.actions(env.conn) if a["id"] == aid)
        with pytest.raises((S.StudioError, AccessError)):
            A.run_action(env, act, _produto(env, "MAL-1"), manual=True)


def test_filtro_tipado_rejeita_campos_desconhecidos(make_env):
    with make_env("A") as env:
        m = _module(env)
        with pytest.raises(Exception, match="não existe"):
            A.save_action(env, module=m, name="F", model="core.produto", kind="enviar", domain=[["senha", "=", 1]])


# --------------------------------------------------------------------------- telas
@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _cleanup_web(conn):
    with conn.transaction():
        env = Environment(conn, user_id=None, company_id=None, company_ids=[], node_id=None, node_tag=None)
        for (name,) in conn.execute("SELECT name FROM studio_module WHERE name LIKE 'mooduo_x_tela%'").fetchall():
            S.uninstall_module(env, name)
            conn.execute("DELETE FROM studio_view WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_cron WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_automation WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_action_child WHERE action_id IN (SELECT id FROM studio_action WHERE module=%s)", (name,))
            conn.execute("DELETE FROM studio_action WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_field WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_model WHERE module=%s", (name,))
            conn.execute("DELETE FROM studio_migration WHERE module=%s", (name,))
            conn.execute("DELETE FROM mooduo_module_state WHERE name=%s", (name,))
            conn.execute("DELETE FROM studio_module WHERE name=%s", (name,))
        S._bump(conn)


def test_studio_pela_tela(web, conn):
    try:
        web.post("/login", data={"login": "bruno", "senha": "mooduo"})
        r = web.get("/studio/modulos/novo")
        assert "Só desenvolvedores" in r.text
        web.get("/logout")
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = web.get("/studio/modulos/novo")
        assert "Identificação" in r.text and "Passo 1 de 2" in r.text
        r = web.post("/studio/modulos/novo", data={"__passo": "0", "__ir": "avancar", "display_name": ""})
        assert "Preencha: Nome do módulo" in r.text
        r = web.post("/studio/modulos/novo", data={"__passo": "0", "__ir": "avancar", "display_name": "Tela Frota",
                                                   "name": "mooduo_x_tela", "summary": "Veículos"})
        assert "Aparência e dependências" in r.text and 'value="Tela Frota"' in r.text
        r = web.post("/studio/modulos/novo", data={"__passo": "1", "__ir": "concluir", "display_name": "Tela Frota",
                                                   "name": "mooduo_x_tela", "icon": "send", "color": "#2F5BD3",
                                                   "__has_depends": "1", "__has_install": "1", "install": "1"})
        assert r.url.path == "/studio/modulos/mooduo_x_tela" and "Instalado" in r.text
        r = web.post("/studio/modelos/novo", data={"__passo": "1", "__ir": "concluir", "module": "mooduo_x_tela",
                                                   "label": "Carro", "scope": "empresa"})
        assert r.url.path == "/studio/modelos/x_carro"
        r = web.post("/studio/campos/novo?model=core.produto",
                     data={"__passo": "3", "__ir": "concluir", "module": "mooduo_x_tela", "label": "Cor da embalagem",
                           "ttype": "char", "help": "Ex.: azul", "__has_required": "1", "__has_store": "1"})
        assert r.url.path == "/studio/modelos/core.produto" and "x_cor_da_embalagem" in r.text
        r = web.post("/studio/visoes/adicionar-campo", data={"module": "mooduo_x_tela", "model": "core.produto",
                                                             "vtype": "form", "field": "x_cor_da_embalagem",
                                                             "position": "after", "anchor": "field:sku"})
        assert "/studio/visoes/mooduo_x_tela.core_produto_form_studio" in str(r.url)
        novo = web.get("/produtos/novo").text
        assert 'name="x_cor_da_embalagem"' in novo and "Ex.: azul" in novo
        r = web.post("/studio/visoes/salvar", data={"acao": "validar", "xml_id": "mooduo_x_tela.quebrada", "is_new": "1",
                                                    "model": "core.produto", "vtype": "form", "module": "mooduo_x_tela",
                                                    "inherit": "mooduo_core.produto_form", "name": "Quebrada",
                                                    "arch": "<data><xpath expr=\"//field[@name='zzz']\" position='after'/></data>"})
        assert "Não achei" in r.text
        # produto pela tela grava o campo novo; ação no menu Ação
        ncm = re.findall(r"/catalogo/ncm/([0-9a-f-]{36})", web.get("/catalogo/ncm?q=19059090").text)[0]
        r = web.post("/produtos", data={"nome": "Caixa", "sku": "TELA-1", "preco_base": "3,00", "ncm_id": ncm,
                                        "x_cor_da_embalagem": "azul"})
        assert 'value="azul"' in r.text
        for pagina in ("/studio/acoes", "/studio/agendadas", "/studio/automacoes", "/studio/acoes/nova"):
            assert web.get(pagina).status_code == 200, pagina
        r = web.post("/studio/acoes/nova", data={"module": "mooduo_x_tela", "name": "Pintar de verde",
                                                 "model": "core.produto", "kind": "atualizar",
                                                 "assignments": "x_cor_da_embalagem = 'verde'",
                                                 "__has_binding": "1", "binding": "1", "__has_active": "1", "active": "1",
                                                 "__has_domain": "1"})
        assert "/studio/acoes/" in str(r.url) and "Ação salva" in r.text
        aid_acao = re.search(r"/studio/acoes/([0-9a-f-]{36})", str(r.url)).group(1)
        # mudar o modelo recarrega o formulário (campos do filtro passam a ser do novo modelo)
        r = web.post("/studio/acoes/nova", data={"__recarregar": "1", "model": "core.parceiro", "kind": "atualizar",
                                                 "module": "mooduo_x_tela", "name": "Rascunho"})
        assert r.status_code == 200 and "Rascunho" in r.text and "Nome (nome)" in r.text
        # regra de automação ligada à ação, com filtro "Aplicar em"
        r = web.post("/studio/automacoes/nova", data={
            "module": "mooduo_x_tela", "name": "Pintar ao criar", "model": "core.produto", "trigger": "ao_criar",
            "__has_active": "1", "active": "1", "__has_action_ids": "1", f"action_ids__{aid_acao}": "1",
            f"action_ids__ord__{aid_acao}": "1", "__has_domain": "1", "domain__0__campo": "preco_base",
            "domain__0__op": ">", "domain__0__valor": "0"})
        assert "Regra salva" in r.text and "/studio/automacoes/" in str(r.url)
        r = web.post("/studio/automacoes/nova", data={"module": "mooduo_x_tela", "name": "Sem ação",
                                                      "model": "core.produto", "trigger": "ao_criar", "__has_action_ids": "1"})
        assert "Preencha: Ações do servidor" in r.text
        # ação programada: salva, executa agora e aparece na lista
        prog = {"module": "mooduo_x_tela", "name": "Pintar de hora em hora", "action_id": aid_acao,
                "interval_number": "1", "interval_type": "horas", "next_run": "2030-01-01T08:00", "priority": "5",
                "__has_active": "1", "active": "1"}
        assert "Preencha: Empresa" in web.post("/studio/agendadas/nova", data={**prog, "company_id": ""}).text
        empresa = str(conn.execute("SELECT id FROM core_company ORDER BY cnpj LIMIT 1").fetchone()[0])
        r = web.post("/studio/agendadas/nova", data={**prog, "company_id": empresa})
        assert "Ação programada salva" in r.text and "/studio/agendadas/" in str(r.url)
        cid_prog = re.search(r"/studio/agendadas/([0-9a-f-]{36})", str(r.url)).group(1)
        r = web.post(f"/studio/agendadas/{cid_prog}/executar", follow_redirects=True)
        assert "Executada" in r.text and "Pintar de hora em hora" in web.get("/studio/agendadas").text
        r = web.post(f"/studio/agendadas/{cid_prog}", data={**prog, "company_id": empresa, "interval_number": "0"})
        assert "maior que zero" in r.text
        assert "Pintar de verde" in web.get("/studio/acoes").text and "Pintar ao criar" in web.get("/studio/automacoes").text
        r = web.post(f"/studio/acoes/{aid_acao}/remover", follow_redirects=True)
        assert "usada por: Pintar ao criar" in r.text
        r = web.post("/studio/acoes/nova", data={"module": "mooduo_x_tela", "name": "Pintar de verde",
                                                 "model": "core.produto", "kind": "atualizar",
                                                 "assignments": "x_cor_da_embalagem = 'verde'", "__has_binding": "1",
                                                 "binding": "1", "__has_active": "1", "active": "1", "__has_domain": "1"})
        assert "/studio/acoes/" in str(r.url)
        lst = web.get("/produtos?q=TELA-1&view=list").text
        assert "Pintar de verde" in lst
        aid = re.search(r"/acoes/([0-9a-f-]{36})/executar", lst).group(1)
        rid = re.search(r'name="ids" value="([0-9a-f-]{36})"', lst).group(1)
        r = web.post(f"/acoes/{aid}/executar", data={"ids": [rid], "back": "/produtos?q=TELA-1"})
        assert r.status_code == 200
        assert 'value="verde"' in web.get(f"/produtos/{rid}").text
        # app novo na tela inicial e registro no app
        assert "Tela Frota" in web.get("/").text
        r = web.post("/x/x_carro", data={"x_name": "Fusca"})
        assert "Fusca" in r.text
        assert "campo criado" in web.get("/studio/auditoria").text
        r = web.get("/studio/modulos/mooduo_x_tela/exportar")
        assert "mooduo_x_tela" in r.text and "x_cor_da_embalagem" in r.text
    finally:
        _cleanup_web(conn)


def test_many2many_tags_na_lista_no_formulario_e_na_grade(make_env):
    """widget=\"many2many_tags\" desenha etiquetas na lista e a busca com × na grade e no formulário."""
    import xml.etree.ElementTree as ET

    from mooduo.web.app import templates
    from mooduo.web.renderer import FormHelper, GridHelper, ListHelper

    class Enviado(dict):
        def getlist(self, key):
            v = self.get(key, [])
            if isinstance(v, list):
                return [x for x in v if x not in (None, "")]
            return [v] if v not in (None, "") else []

    with make_env("A") as env:
        user = env["core.user"].search(limit=1)
        row = dict(user._records[0])
        assert row["company_ids"]
        L = ListHelper(env, type(user), names={}, active_company="")
        caixa = templates.env.get_template("_arch.html").make_module()
        nome = L.ref_label("core.company", row["company_ids"][0])
        html = str(caixa.cell(ET.fromstring('<field name="company_ids" widget="many2many_tags"/>'), row, L))
        assert "o-m2m-tag" in html and nome in html
        cru = str(caixa.cell(ET.fromstring('<field name="company_ids"/>'), row, L))
        assert "o-m2m-tag" not in cru and nome in cru

        root = ET.fromstring('<form><field name="company_ids" widget="many2many_tags"/></form>')
        R = FormHelper(env, type(user), root, row=row, submitted=None, names={}, active_company="")
        form_html = str(caixa.widget(root.find("field"), R.f("company_ids"), R))
        assert 'data-rel="many2many"' in form_html and "o-rel-tag" in form_html and nome in form_html

        m = _module(env, name="mooduo_x_tags")
        S.create_model(env, module=m, label="Marcador")
        S.add_field(env, module=m, model="x_marcador", name="x_cliente", label="Cliente",
                    ttype="many2one", relation="core.parceiro")
        S.add_field(env, module=m, model="x_marcador", name="x_produtos", label="Produtos",
                    ttype="many2many", relation="core.produto")
        S.add_field(env, module=m, model="core.parceiro", name="x_marcadores", label="Marcadores",
                    ttype="one2many", relation="x_marcador", inverse="x_cliente")
        p1, p2 = _produto(env, "TAG-1"), _produto(env, "TAG-2")
        cli = env["core.parceiro"].create({"nome": "Cliente das etiquetas"})
        marca = env["x_marcador"].create({"x_name": "Linha", "x_cliente": cli.id, "x_produtos": [p1.id]})
        arch = ET.fromstring(
            '<field name="x_marcadores"><list>'
            '<field name="x_name"/>'
            '<field name="x_produtos" widget="many2many_tags"/>'
            '</list></field>')
        form = ET.fromstring(f"<form>{ET.tostring(arch, encoding='unicode')}</form>")
        RF = FormHelper(env, type(cli), form, row=dict(env["core.parceiro"].browse([cli.id])._records[0]),
                        submitted=None, names={}, active_company="")
        G = GridHelper(RF, arch)
        assert "TAG-1" in str(caixa.grid_cell(G, arch.find("list")[1], G.rows()[0], 0))
        assert 'data-rel="many2many"' in str(caixa.grid_cell(G, arch.find("list")[1], G.rows()[0], 0))
        lista = str(caixa.cell(
            ET.fromstring('<field name="x_produtos" widget="many2many_tags"/>'),
            dict(env["x_marcador"].browse([marca.id])._records[0]),
            ListHelper(env, type(marca), names={}, active_company="")))
        assert "o-m2m-tag" in lista and "TAG-1" in lista

        base = "x_marcadores.0."
        igual = Enviado({base + "id": str(marca.id), base + "x_name": "Linha", base + "x_produtos": [str(p1.id)]})
        assert G.commands(igual) == []
        troca = Enviado({base + "id": str(marca.id), base + "x_name": "Linha",
                         base + "x_produtos": [str(p1.id), str(p2.id)]})
        cmds = G.commands(troca)
        assert len(cmds) == 1 and cmds[0][0] == "update" and set(cmds[0][2]["x_produtos"]) == {p1.id, p2.id}
        with pytest.raises(ValueError, match="Produtos"):
            G.commands(Enviado({base + "id": str(marca.id), base + "x_name": "Linha",
                                base + "x_produtos": ["nao-e-uuid"]}))

        # situação (seleção) com o mesmo widget vira etiqueta colorida, não texto puro
        ped = ListHelper(env, type(env["venda.pedido"]), names={}, active_company="")
        sit = str(caixa.cell(ET.fromstring('<field name="estado" widget="many2many_tags"/>'),
                             {"estado": "faturado"}, ped))
        assert "o-badge-ok" in sit and "Faturado" in sit
        conf = str(caixa.cell(ET.fromstring('<field name="estado" widget="many2many_tags"/>'),
                              {"estado": "confirmado"}, ped))
        assert "o-badge-info" in conf and "Confirmado" in conf
