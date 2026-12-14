"""Teste ponta a ponta do MCP em STAGING (nunca em produção): transporte, catálogo, leitura, escrita simulada e recusas.

Uso (a chave vem do ambiente e nunca é impressa):
    MOODUO_MCP_E2E_URL=https://staging.exemplo/mcp MOODUO_MCP_E2E_CHAVE=... python scripts/mcp_e2e_staging.py

A conexão de teste deve ter perfil "operacional" ou "amplo", com leitura de mooduo_clientes e mooduo_catalogo.
O script recusa rodar contra app.mooduo.com.br.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("MOODUO_MCP_E2E_URL", "").rstrip("/")
CHAVE = os.environ.get("MOODUO_MCP_E2E_CHAVE", "")
PRODUCAO = ("app.mooduo.com.br",)


def rpc(metodo, params=None, *, ident=1, cab=None, chave=None):
    corpo = {"jsonrpc": "2.0", "method": metodo, **({"id": ident} if ident is not None else {}),
             **({"params": params} if params is not None else {})}
    req = urllib.request.Request(URL, data=json.dumps(corpo).encode(), method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18", "Authorization": "Bearer " + (CHAVE if chave is None else chave),
        **(cab or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            texto = r.read().decode()
            return r.status, (json.loads(texto) if texto else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def main() -> int:
    if not URL or not CHAVE:
        print("Defina MOODUO_MCP_E2E_URL e MOODUO_MCP_E2E_CHAVE.")
        return 2
    if any(p in URL for p in PRODUCAO):
        print("Recusado: este script é só para staging.")
        return 2
    falhas = []

    def conferir(nome, ok):
        print(("OK  " if ok else "FALHA ") + nome)
        if not ok:
            falhas.append(nome)

    st, r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "e2e", "version": "1"}})
    conferir("initialize", st == 200 and r and "result" in r)
    st, _ = rpc("notifications/initialized", ident=None)
    conferir("notificação 202", st == 202)
    st, r = rpc("tools/list")
    tools = {t["name"]: t for t in (r or {}).get("result", {}).get("tools", [])}
    conferir("tools/list", st == 200 and bool(tools))
    conferir("sem fiscal/DF-e/configurações", not any(("fiscal_emitido" in n or "__dfe_" in n or "settings_" in n)
                                                     for n in tools))
    conferir("catálogo <= 256", len(tools) <= 256)
    busca = next((n for n in tools if n.endswith("core_parceiro_buscar")), None)
    if busca:
        st, r = rpc("tools/call", {"name": busca, "arguments": {"limite": 1}})
        conferir("leitura genérica", st == 200 and r["result"]["isError"] is False)
        st, r = rpc("tools/call", {"name": busca, "arguments": {"limite": 999}})
        conferir("argumento inválido = isError", st == 200 and r["result"]["isError"] is True)
    criar = next((n for n in tools if n.endswith("core_produto_criar")), None)
    if criar:
        st, r = rpc("tools/call", {"name": criar, "arguments": {"registros": [{"sku": "E2E-SIM", "nome": "E2E"}],
                                                               "simular": True}})
        conferir("escrita simulada não grava", st == 200 and r["result"]["structuredContent"].get("nada_gravado"))
    st, r = rpc("tools/call", {"name": "nao_existe"})
    conferir("ferramenta desconhecida = -32602", st == 200 and r["error"]["code"] == -32602)
    st, _ = rpc("ping", cab={"Origin": "https://evil.example"})
    conferir("Origin = 403", st == 403)
    st, _ = rpc("ping", chave="mdu_" + "x" * 43)
    conferir("token mdu_ = 401", st == 401)
    print(f"{len(falhas)} falha(s)")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
