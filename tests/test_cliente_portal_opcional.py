"""A ficha de cliente não depende do módulo Website (erro 500 na homologação)."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.qa_helpers import empresa_isolada  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def portal():
    """Executa a função real isolada, permitindo simular banco sem a tabela (sem DDL)."""
    source = ROOT / "mooduo/web/records.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_portal_cliente_url")
    node.body = [n for n in node.body if not isinstance(n, ast.ImportFrom)]
    scope = {"segmentos": SimpleNamespace(desligados=lambda conn, cid: conn.desligados),
             "instalados": lambda conn: conn.instalados,
             "Filter": SimpleNamespace(eq=lambda field, value: (field, value))}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), scope)
    return scope["_portal_cliente_url"]


class Env:
    company_id = "empresa A"

    def __init__(self, installed, disabled=False, table=True, site=True, registry=True):
        self.conn = self
        self.instalados = {"mooduo_website"} if installed else set()
        self.desligados = {"mooduo_website"} if disabled else set()
        self.table, self.site, self.registry = table, site, registry
        self.queries = 0
        self.lookups = 0

    def __contains__(self, model):
        return self.registry and model == "site.site"

    def execute(self, sql):
        assert sql == "SELECT to_regclass('site_site') IS NOT NULL"
        self.queries += 1
        return SimpleNamespace(fetchone=lambda: (self.table,))

    def __getitem__(self, model):
        assert model == "site.site" and self.table
        return self

    def search(self, domain, *, limit):
        self.lookups += 1
        assert domain == ("company_id", self.company_id) and limit == 1
        return self.site


@pytest.mark.parametrize("kwargs,queries", [
    ({"installed": False}, 0),
    ({"installed": True, "disabled": True}, 0),
    ({"installed": True, "registry": False}, 0),
    ({"installed": True, "table": False}, 1),
    ({"installed": True, "site": False}, 1),
])
def test_cliente_sem_portal_nao_quebra(portal, kwargs, queries):
    env = Env(**kwargs)
    ctx = {"user": {"is_admin": True}}
    assert portal(env, ctx, "core.parceiro", SimpleNamespace(id="id", company_id=env.company_id)) is None
    assert env.queries == queries
    assert env.lookups == int(kwargs.get("site") is False)


def test_portal_somente_admin_e_empresa_ativa(portal):
    env = Env(installed=True)
    ctx = {"user": {"is_admin": True}}
    rec = SimpleNamespace(id="id", company_id=env.company_id)
    assert portal(env, ctx, "core.produto", rec) is None
    assert portal(env, {"user": {"is_admin": False}}, "core.parceiro", rec) is None
    assert portal(env, ctx, "core.parceiro", SimpleNamespace(id="id", company_id="empresa B")) is None
    assert env.queries == env.lookups == 0
    assert portal(env, ctx, "core.parceiro", rec) == "/site/portal/id"
    assert env.queries == env.lookups == 1


def test_http_cliente_sem_website(database, monkeypatch, empresa_isolada):  # noqa: F811
    """Mesmo com o código do site importado, uma instalação sem Website abre o cadastro."""
    from fastapi.testclient import TestClient

    from mooduo.modules import installer
    from mooduo.web.app import app
    from tests.qa_helpers import _admin, env_commit

    with _admin() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (empresa_isolada.user_id,))
    with env_commit(empresa_isolada.id) as env:
        cliente = env["core.parceiro"].create({"company_id": empresa_isolada.id, "nome": "Cliente QA sem Website"})
        cid = cliente.id
    original = installer.instalados
    monkeypatch.setattr(installer, "instalados", lambda conn: original(conn) - {"mooduo_website"})
    with TestClient(app) as c:
        login = c.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha},
                       follow_redirects=False)
        assert login.status_code == 303
        ficha = c.get(f"/clientes/{cid}")
        assert ficha.status_code == 200
        assert "Cliente QA sem Website" in ficha.text
        assert f"/site/portal/{cid}" not in ficha.text
