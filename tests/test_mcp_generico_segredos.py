"""P0.0 no P0: a camada controlada não lê segredo nem grava fiscal, nem com token de administrador (achado do Fiscal).

Adapta tests/test_mcp_generico_segredos.py (#345, servidor genérico antigo) ao generico.py/denylist.py do mooduo_mcp.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_mcp import denylist as D
from mooduo.addons.mooduo_mcp import generico as G
from mooduo.addons.mooduo_mcp import nucleo as N
from mooduo.addons.mooduo_service import acesso as AC
from mooduo.orm.registry import registry
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O
from tests.test_mooduo_mcp_p0 import _conexao

BLOQUEADOS = ("fiscal.", "dfe.", "escrituracao.", "settings.")


def test_catalogo_sem_fiscal_dfe_settings_nem_escrita_em_empresa(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        nomes = {t["name"] for t in N.ferramentas(env, cid)}
        for nome in registry:
            if nome.startswith(BLOQUEADOS) and nome not in D.FISCAL_REFERENCIA:
                for op in G.LEITURA + G.ESCRITA:
                    assert G.nome_ferramenta("x", nome, op).split("__", 1)[1] not in {n.split("__", 1)[-1] for n in nomes}
                    assert N.resolver(env, cid, G.nome_ferramenta("fiscal_br", nome, op)) is None
        assert not any(n.endswith(("core_company_criar", "core_company_alterar")) for n in nomes)


def test_cert_pfx_e_binarios_fora_da_leitura(make_env):
    cls = registry["core.company"]
    legiveis = G.legiveis(cls)
    assert "cert_pfx" not in legiveis and "cert_senha_enc" not in legiveis
    for nome in registry:
        modelo = registry[nome]
        for campo in G.legiveis(modelo):
            assert not isinstance(modelo._fields[campo], D.F.Binary), (nome, campo)
    with make_env("A") as env:
        with pytest.raises(G.Recusa):
            G.ler(env, "core.company", {"ids": [str(env.company_id)], "campos": ["cert_pfx"]})
        linhas = G.ler(env, "core.company", {"ids": [str(env.company_id)]})["registros"]
        assert linhas and all("cert_pfx" not in r and "cert_senha_enc" not in r for r in linhas)


def test_filtro_nao_vira_oraculo_de_segredo(make_env):
    with make_env("A") as env:
        with pytest.raises(G.Recusa):
            G.buscar(env, "core.company", {"filtros": [["cert_pfx", "preenchido"]]})
        with pytest.raises(G.Recusa):
            G.buscar(env, "core.company", {"filtros": [["cert_senha_enc", "=", "x"]]})
        with pytest.raises(G.Recusa):
            G.buscar(env, "core.company", {"ordem": "cert_pfx"})


@pytest.mark.parametrize("modelo", ["settings.value", "fiscal.emitido", "core.company", "pdv.config", "fin.caixa",
                                    "svc.tipo", "dfe.documento"])
def test_modelos_sensiveis_sem_ferramenta_e_sem_escrita(make_env, modelo):
    if modelo not in registry:
        pytest.skip(f"{modelo} não instalado")
    assert not D.modelo_gravavel(modelo)
    if modelo.startswith(BLOQUEADOS):
        assert not D.modelo_legivel(modelo)
    with make_env("A") as env:
        _, cid = _conexao(env)
        for op in G.ESCRITA:
            assert N.resolver(env, cid, G.nome_ferramenta("core", modelo, op)) is None


def test_http_token_mdu_admin_e_recusado_no_mcp(make_env):
    with make_env("A", rollback=False) as a:
        cid = a.company_id
        admin = a.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    db.init_pool().check()
    with db.init_pool().connection() as conn:
        token, _ = AC.criar_token(conn, admin, cid, "teste p0.0 " + uuid.uuid4().hex[:6])
    try:
        with TestClient(W.app, base_url=O.ISSUER) as c:
            for metodo, params in (("tools/list", {}), ("tools/call", {"name": "mooduo_settings_value_search",
                                                                       "arguments": {}})):
                r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params},
                           headers={"Authorization": "Bearer " + token})
                assert r.status_code == 401 and "result" not in r.text
    finally:
        with db.init_pool().connection() as conn, conn.transaction():
            conn.execute("DELETE FROM svc_token WHERE token_hash = %s", (AC._hash(token),))
