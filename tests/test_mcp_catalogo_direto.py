from types import SimpleNamespace

import pytest

from mooduo.addons.mooduo_mcp import catalogo
from mooduo.web import mcp_oauth, mcp_web


class Produtos:
    _fields = {campo: object() for campo in catalogo.CAMPOS}

    def __init__(self):
        self.itens = []

    def search(self, filtro, limit):
        return self.itens[:limit]

    def create(self, vals):
        obj = SimpleNamespace(id="produto-1", valores=vals)
        self.itens.append(obj)
        return obj


class Conexao:
    def execute(self, sql, params):
        assert "pg_advisory_xact_lock" in sql
        return None


class Ambiente:
    company_id = "empresa-1"
    conn = Conexao()

    def __init__(self):
        self.produtos = Produtos()

    def __getitem__(self, key):
        assert key == catalogo.MODELO
        return self.produtos


def test_cadastra_produto_e_preco_na_empresa():
    env = Ambiente()
    result = catalogo.executar_direto(env, "create", {"valores": {
        "sku": "A-01", "nome": "Produto", "preco_base": "12.50"}})
    assert result["estado"] == "gravado"
    assert env.produtos.itens[0].valores == {"sku": "A-01", "nome": "Produto", "preco_base": "12.50", "company_id": "empresa-1"}
    with pytest.raises(ValueError):
        catalogo.executar_direto(env, "create", {"valores": {"sku": "A-01", "nome": "Outro"}})


def test_bloqueia_empresa_e_campos_nao_permitidos():
    env = Ambiente()
    with pytest.raises(ValueError):
        catalogo.executar_direto(env, "create", {"valores": {"sku": "A", "nome": "X", "company_id": "outra"}})


def test_atualiza_por_sku(monkeypatch):
    produto = SimpleNamespace(id="produto-2", write=lambda vals: gravados.update(vals))
    gravados = {}
    monkeypatch.setattr(catalogo, "_produto", lambda env, sku: produto)
    result = catalogo.executar_direto(Ambiente(), "write", {"sku": "A", "valores": {"nome": "Novo", "preco_base": "7.77"}})
    assert result["sku"] == "A"
    assert gravados == {"nome": "Novo", "preco_base": "7.77"}


def test_ferramentas_diretas_exigem_consentimento_de_escrita():
    snapshot = {"leitura": ["search", "read"], "escrita": ["create", "write"],
                "modulos": [], "consultas": [], "reg_leitura": [], "reg_escrita": []}
    _, _, leitura, _ = mcp_oauth._concessao(snapshot, [mcp_oauth.LEITURA], False)
    _, _, legado, _ = mcp_oauth._concessao(snapshot, [mcp_oauth.ESCOPO, catalogo.SCOPE], True)
    _, _, escrita, _ = mcp_oauth._concessao(snapshot, [mcp_oauth.LEITURA, mcp_oauth.ESCRITA], True)
    assert not set(catalogo.DIRETOS.values()).intersection(leitura)
    assert not set(catalogo.DIRETOS.values()).intersection(legado)
    assert set(catalogo.DIRETOS.values()).issubset(escrita)


def test_catalogo_nao_amplia_conexao_legada(monkeypatch):
    monkeypatch.setattr(mcp_web, "_snapshot_oauth", lambda env, conexao: (None, None))
    ferramentas = [catalogo.definicao("create"), catalogo.definicao_direta("create")]
    assert [f["name"] for f in mcp_web._restringir_catalogo(None, None, ferramentas)] == [catalogo.NOMES["create"]]


@pytest.mark.parametrize("op", ["create", "write"])
def test_catalogo_direto_preserva_limites_do_lab(monkeypatch, op):
    from mooduo.orm.env import AccessError

    class AmbienteLab(Ambiente):
        def __contains__(self, modelo):
            return modelo == catalogo.MODELO

    env = AmbienteLab()
    env.produtos._fields = {campo: SimpleNamespace(custom=False) for campo in catalogo.CAMPOS}
    monkeypatch.setattr(catalogo.O, "modo_lab", lambda conn: True)
    schema = catalogo.definicao_direta(op, env=env)["inputSchema"]["properties"]["valores"]["properties"]
    assert "preco_base" in schema and "nome" in schema
    assert "valor_compra" not in schema and "observacao" not in schema
    args = {"valores": {"nome": "Produto", "valor_compra": "12.50"}}
    if op == "create":
        args["valores"]["sku"] = "QA"
    else:
        args["sku"] = "QA"
    with pytest.raises(AccessError):
        catalogo.executar_direto(env, op, args)
    assert env.produtos.itens == []
