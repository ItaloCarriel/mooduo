"""MCP real via HTTP, apenas produtos e propostas sintéticas em PostgreSQL."""
import json
from decimal import Decimal
from uuid import UUID, uuid4

from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, propostas_lote as P
from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO
from mooduo.web import mcp_web as M
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_mooduo_mcp_catalogo import _formulario, garantir_modulo_mcp


def test_lab_mcp_catalogo_leitura_propostas_e_revogacao(web_qa, companies, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    sku = "MCP-CUSTO-" + uuid4().hex[:10]
    with env_commit(cid) as e:
        e.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (cid, C.MODULO))
        K.gerar(e, "mooduo_catalogo", "todas")
        token = C.emitir(e, "Conexão QA custo", uid, 7, operacoes=list(K.NOMES))
        pid = e["core.produto"].create({"sku": sku, "nome": "Produto QA", "preco_base": 15000,
                                       "valor_compra": Decimal("9817.43"), "observacao": "Nota não revisada"}).id
    with env_commit(companies["B"]) as e:
        oid = e["core.produto"].create({"sku": sku + "-B", "nome": "Produto B",
                                       "valor_compra": Decimal("8765.21"), "preco_base": 12000}).id
    with _admin() as adm:
        adm.execute("INSERT INTO core_compartilhamento(model,record_id,company_id) VALUES ('core.produto',%s,%s)",
                    (oid, cid))

    def rpc(method, params=None):
        r = web_qa.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                        headers={"Authorization": "Bearer " + token})
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store", r.text
        return r.json()

    def call(op, args):
        body = rpc("tools/call", {"name": K.NOMES[op], "arguments": args})
        if body.get("error") or body["result"].get("isError"):
            assert "9817.43" not in str(body) and "8765.21" not in str(body)
            return None
        return json.loads(body["result"]["content"][0]["text"])

    try:
        # Histórico real gerado pelo fluxo anterior, preservado e nunca renderizado no lab.
        antigo = call("write", {"sku": sku, "valores": {"valor_compra": "7000.00"}})
        assert Decimal(antigo["previa"]["campos"]["valor_compra"]) == Decimal("9817.43")
        caminho_antigo = "/integracoes/mcp/propostas/" + antigo["id"]
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as e:
            gids = O.grupos_custo_parcial_do_lab(e.conn)
        ferramentas = {t["name"]: t for t in rpc("tools/list")["result"]["tools"]}
        campos = ferramentas[K.NOMES["write"]]["inputSchema"]["properties"]["valores"]["properties"]
        assert "preco_base" in campos and "valor_compra" not in campos and "observacao" not in campos
        assert K.NOMES["search"] in ferramentas and K.NOMES["read"] in ferramentas
        assert all(n not in ferramentas for n in P.TOOLS if P.TOOLS[n] == P.IMPORTAR)
        for fase in ("sem", "com", "revogado"):
            if fase == "com":
                with _admin() as adm:
                    for c in (VER_CUSTO, ALTERAR_CUSTO):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gids[c]))
            elif fase == "revogado":
                with _admin() as adm:
                    for c in (VER_CUSTO, ALTERAR_CUSTO):
                        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[c]))
            leitura = call("read", {"sku": sku})
            assert leitura["nome"] == "Produto QA" and Decimal(leitura["preco_base"]) == 15000
            assert "observacao" not in leitura
            if fase == "com":
                assert Decimal(leitura["valor_compra"]) == Decimal("9817.43")
            else:
                assert "valor_compra" not in leitura
            assert call("read", {"sku": sku + "-B"}) is None
            assert call("write", {"sku": sku, "valores": {"valor_compra": "8000.00"}}) is None
            assert call("write", {"sku": sku, "valores": {"observacao": "Indisponível"}}) is None
            assert call("search", {"busca": "9817.43"})["quantidade"] == 0
        nova = call("write", {"sku": sku, "valores": {"nome": "Produto QA revisado"}})
        assert nova["previa"]["campos"] == {"nome": "Produto QA"}
        with env_commit(cid) as e:
            assert K.obter(e, UUID(antigo["id"])) is None
            assert e.conn.execute("SELECT count(*) FROM mcp_produto_proposta WHERE company_id=%s", (cid,)).fetchone()[0] == 2
            assert e["core.produto"].browse(pid).valor_compra == Decimal("9817.43")
        # Revisor administrativo real; o histórico econômico permanece oculto mesmo a ele.
        with _admin() as adm:
            adm.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
        web_qa.post("/logout")
        assert web_qa.post("/login", data={"login": web_qa.empresa.login, "senha": web_qa.empresa.senha},
                           follow_redirects=False).status_code == 303
        r = web_qa.get(caminho_antigo)
        assert r.status_code == 404 and "9817.43" not in r.text
        caminho_novo = "/integracoes/mcp/propostas/" + nova["id"]
        r = web_qa.get(caminho_novo)
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
        assert "Produto QA revisado" in r.text
        dados = {"mcp_csrf": _formulario(r.text), "decisao": "aprovar"}
        assert web_qa.post(caminho_antigo, data=dados, follow_redirects=False).status_code == 404
        assert web_qa.post(caminho_novo, data=dados, follow_redirects=False).status_code == 303
        with env_commit(cid) as e:
            p = e["core.produto"].browse(pid)
            assert p.nome == "Produto QA revisado" and p.valor_compra == Decimal("9817.43")
            assert e.conn.execute("SELECT estado FROM mcp_produto_proposta WHERE id=%s",
                                  (UUID(antigo["id"]),)).fetchone()[0] == "pendente"
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_compartilhamento WHERE record_id=%s AND company_id=%s", (oid, cid))
        with env_commit(companies["B"]) as e:
            e["core.produto"].browse(oid).archive()
