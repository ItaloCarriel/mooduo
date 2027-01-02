"""MCP HTTP real: não anunciar nem executar consultas documentais em revisão."""
import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, consultas as Q
from mooduo.orm import AccessError, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import mcp_web as M
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_mooduo_mcp_catalogo import garantir_modulo_mcp


def test_documentos_mcp_chave_anterior_sem_atributos_brutos(web_qa, monkeypatch):  # noqa: F811
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    cid, uid, grupo = web_qa.empresa.id, web_qa.empresa.user_id, uuid4()

    with env_commit(cid) as env:
        env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (cid, C.MODULO))
        K.gerar(env, "mooduo_fatura", "leitura")
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "MCP QA", "qa-mcp-" + grupo.hex[:12]))
        for model in ("compra.pedido", "venda.pedido", "fin.movimento"):
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, model))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, grupo))
        token = C.emitir(env, "QA somente leitura documentos", uid, 7, modulos_leitura=["mooduo_fatura"])
        nome = "QA reservado " + uuid4().hex
        mov = env["fin.movimento"].create({"tipo": "compra", "nome": nome,
                                         "data": date(2026, 12, 27), "valor_total": Decimal("7819.43")}).id
        venda = env["venda.pedido"].create({"nome": "QA venda", "data": date(2026, 12, 27)}).id

    def rpc(method, params=None):
        r = web_qa.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                        headers={"Authorization": "Bearer " + token})
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
        return r.json()

    def nomes():
        return {x["name"] for x in rpc("tools/list")["result"]["tools"]}

    fechadas = {"buscar_compras", "ler_compras", "buscar_faturas", "ler_faturas"}
    vendas = {"buscar_vendas", "ler_vendas"}
    gids = {}
    try:
        assert fechadas | vendas <= nomes()
        anterior = rpc("tools/call", {"name": "ler_faturas", "arguments": {"id": str(mov)}})
        registros = json.loads(anterior["result"]["content"][0]["text"])["registros"]
        assert [r["id"] for r in registros] == [str(mov)]
        assert registros[0]["nome"] == nome
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as env:
            gids = O.grupos_custo_parcial_do_lab(env.conn)
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            assert not (nomes() & fechadas)
            assert vendas <= nomes()
            for tela in fechadas:
                args = {"id": str(mov)} if tela.startswith("ler") else {"limite": 1}
                resposta = rpc("tools/call", {"name": tela, "arguments": args})
                assert "error" in resposta and nome not in str(resposta) and "7819.43" not in str(resposta)
                with env_commit(cid) as env:
                    _, op, view = Q.TOOLS[tela]
                    with pytest.raises(AccessError, match="Documento em revisão"):
                        Q.chamar(env, op, view, args)
            ok = rpc("tools/call", {"name": "ler_vendas", "arguments": {"id": str(venda)}})
            assert json.loads(ok["result"]["content"][0]["text"])["quantidade"] == 1
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, grupo))
            for key in (VER_CUSTO, VER_MARGEM):
                if key in gids:
                    adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[key]))
            adm.execute("DELETE FROM acesso_permissao WHERE grupo_id=%s", (grupo,))
            adm.execute("DELETE FROM acesso_grupo WHERE id=%s", (grupo,))
