"""P0.0: o /mcp genérico não lê segredo nem grava fiscal, nem com token de administrador (achado do Fiscal, 14/12)."""
import pytest
from fastapi.testclient import TestClient
from mooduo.addons.mooduo_service import acesso as AC
from mooduo.orm import AccessError
from mooduo.orm.registry import registry

from mooduo import db
from mooduo.web import app as W
from mooduo.web import mcp_web as G

BLOQUEADOS = ("fiscal.", "dfe.", "escrituracao.", "settings.")


def _nomes(env):
    return {t["name"]: t for t in G._catalog(env)}


def test_catalogo_sem_fiscal_dfe_settings(make_env):
    with make_env("A") as env:                      # sem usuário = superusuário: o pior caso
        nomes = _nomes(env)
    for nome in registry:
        if nome.startswith(BLOQUEADOS):
            for op in G._OPS:
                assert G._tool_name(nome, op) not in nomes, nome
    assert "mooduo_core_company_read" in nomes
    assert "mooduo_core_company_write" not in nomes and "mooduo_core_company_create" not in nomes


def test_cert_pfx_e_binarios_fora_da_leitura(make_env):
    cls = registry["core.company"]
    campos = G._fields(cls)
    assert "cert_pfx" not in campos and "cert_senha_enc" not in campos
    for nome in registry:
        modelo = registry[nome]
        for campo in G._fields(modelo):
            assert not isinstance(modelo._fields[campo], G.F.Binary), (nome, campo)
    with make_env("A") as env:
        esquema = _nomes(env)["mooduo_core_company_read"]["inputSchema"]
        assert "cert_pfx" not in esquema["properties"]["fields"]["items"]["enum"]
        with pytest.raises(ValueError):
            G._execute(env, "core.company", "read", {"ids": [str(env.company_id)], "fields": ["cert_pfx"]})
        linhas = G._execute(env, "core.company", "read", {"ids": [str(env.company_id)]})["records"]
        assert linhas and all("cert_pfx" not in r and "cert_senha_enc" not in r for r in linhas)


def test_filtro_nao_vira_oraculo_de_segredo(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            G._execute(env, "core.company", "search", {"domain": [["cert_pfx", "preenchido", None]]})
        with pytest.raises(ValueError):
            G._execute(env, "core.company", "search", {"domain": {"ou": [["cert_senha_enc", "=", "x"]]}})
        with pytest.raises(ValueError):
            G._execute(env, "core.company", "search", {"order": "cert_pfx"})


@pytest.mark.parametrize("modelo,op,args", [
    ("settings.value", "search", {}),                                       # CSC e chaves type: secret
    ("settings.value", "write", {"ids": ["00000000-0000-0000-0000-000000000000"],
                                 "values": {"key": "fiscal.ambiente"}}),
    ("settings.value", "create", {"values": {"key": "fiscal.ambiente", "value": "producao"}}),
    ("fiscal.emitido", "create", {"values": {"situacao": "autorizada"}}),   # dispararia lançamento
    ("fiscal.emitido", "search", {}),
    ("core.company", "write", {"ids": ["00000000-0000-0000-0000-000000000000"], "values": {"nome": "x"}}),
    ("pdv.config", "write", {"ids": ["00000000-0000-0000-0000-000000000000"], "values": {"emitir_nfce": True}}),
    ("fin.caixa", "write", {"ids": ["00000000-0000-0000-0000-000000000000"], "values": {"emitir_nfce": True}}),
    ("svc.tipo", "write", {"ids": ["00000000-0000-0000-0000-000000000000"],
                           "values": {"emite_nfse_automatica": True}}),
])
def test_execucao_recusa_modelos_bloqueados(make_env, modelo, op, args):
    if modelo not in registry:
        pytest.skip(f"{modelo} não instalado")
    with make_env("A") as env, pytest.raises(AccessError):
        G._execute(env, modelo, op, args)


def test_modelos_que_emitem_sem_escrita(make_env):
    with make_env("A") as env:
        nomes = _nomes(env)
    for nome in registry:
        if nome.startswith(("pdv.", "fin.caixa", "svc.", "core.company", "pos.")):
            assert G._tool_name(nome, "write") not in nomes and G._tool_name(nome, "create") not in nomes, nome


def test_dfe_recusado(make_env):
    dfe = sorted(n for n in registry if n.startswith(("dfe.", "escrituracao.")))
    if not dfe:
        pytest.skip("sem DF-e instalado")
    with make_env("A") as env:
        for nome in dfe:
            with pytest.raises(AccessError):
                G._execute(env, nome, "search", {})


def test_http_token_mdu_admin_nao_le_csc_nem_grava_fiscal(make_env):
    with make_env("A", rollback=False) as a:
        cid = a.company_id
        admin = a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    db.init_pool().check()          # descarta conexões do pool derrubadas pela recriação do banco de teste
    with db.init_pool().connection() as conn:
        token, _ = AC.criar_token(conn, admin, cid, "teste p0.0")
    try:
        with TestClient(W.app) as c:
            def rpc(metodo, params=None):
                return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}},
                              headers={"Authorization": "Bearer " + token})
            nomes = {t["name"] for t in rpc("tools/list").json()["result"]["tools"]}
            assert not any(n.startswith(("mooduo_settings_", "mooduo_fiscal_", "mooduo_dfe_")) for n in nomes)
            for nome, args in (("mooduo_settings_value_search", {}),
                               ("mooduo_fiscal_emitido_create", {"values": {"situacao": "autorizada"}}),
                               ("mooduo_settings_value_create", {"values": {"key": "fiscal.ambiente"}})):
                r = rpc("tools/call", {"name": nome, "arguments": args})
                assert r.status_code == 400 and "result" not in r.json(), nome
            r = rpc("tools/call", {"name": "mooduo_core_company_read", "arguments": {"ids": [str(cid)]}})
            assert r.status_code == 200 and "cert_pfx" not in r.text and "cert_senha_enc" not in r.text
    finally:
        with db.init_pool().connection() as conn, conn.transaction():
            conn.execute("DELETE FROM svc_token WHERE token_hash = %s", (AC._hash(token),))
