"""Erros 215 e 214 dos Logs de erro.

215: a tela do caixa sempre deixa uma venda em rascunho no terminal; o envio offline batia nela e
     ficava tentando para sempre (e gravando aviso a cada tentativa).
214: HEAD /pdv/sw.js devolvia 405 (rota só aceitava GET).
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _forma, _loja, _produto
from tests.test_pdv_offline import _payload


def test_envio_offline_nao_mexe_no_rascunho_aberto_do_terminal(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env, preco="38.90")
        caixa, sessao, _p = _loja(env)
        aberta = S.venda_do_caixa(env, caixa.id)            # tela do caixa aberta (cria o rascunho)
        dados = _payload(caixa, sessao, arroz, dinheiro, qtd="1", valor="38.90")
        dados["pagamentos"][0]["valor_recebido"] = "50.00"  # como no log 215: troco em dinheiro
        r = S.sincronizar_venda(env, dados)
        assert r["numero"] and r["duplicada"] is False
        enviada = env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1)
        assert enviada.estado == "paga" and enviada.id != aberta.id
        rascunho = env["pos.venda"].browse([aberta.id])
        assert rascunho.estado == "rascunho"                 # a venda da tela continua lá, intacta
        assert not S.totais(env, aberta.id)["itens"]
        assert S.venda_do_caixa(env, caixa.id).id == aberta.id
        # reenvio (retentativa do navegador) é idempotente
        assert S.sincronizar_venda(env, dados)["duplicada"] is True


@pytest.fixture()
def web_admin():
    from mooduo.web.app import app

    from mooduo import seed

    senha = getattr(seed, "ADMIN_PASSWORD", None) or "mooduo"
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/login", data={"login": "admin", "senha": senha})
        if "/login" in str(r.url):                          # admin ainda com a senha de demonstração
            r = c.post("/login", data={"login": "admin", "senha": "mooduo"})
        assert r.status_code == 200 and "/login" not in str(r.url), r.url
        yield c


def test_falha_passageira_no_envio_pede_nova_tentativa_sem_gravar_log(web_admin, conn, monkeypatch):
    from psycopg import errors as pgerr

    from mooduo.web import pdv_web

    def trava(env, venda):
        raise pgerr.LockNotAvailable("could not obtain lock")

    monkeypatch.setattr(pdv_web.S, "sincronizar_venda", trava)
    antes = conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE caminho = '/pdv/api/sincronizar'").fetchone()[0]
    r = web_admin.post("/pdv/api/sincronizar", json={"vendas": [{"uuid": "586a262d-0000-4000-8000-000000000001"}]})
    assert r.status_code == 200, r.text
    res = r.json()["resultados"][0]
    assert res["ok"] is False and res["tentar_depois"] is True
    depois = conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE caminho = '/pdv/api/sincronizar'").fetchone()[0]
    assert depois == antes


def test_erro_de_verdade_no_envio_nao_pede_nova_tentativa(web_admin, monkeypatch):
    from mooduo.web import pdv_web

    def recusa(env, venda):
        raise ValueError("O caixa desta venda já foi fechado. A venda offline precisa ser revista no escritório.")

    monkeypatch.setattr(pdv_web.S, "sincronizar_venda", recusa)
    r = web_admin.post("/pdv/api/sincronizar", json={"vendas": [{"uuid": "586a262d-0000-4000-8000-000000000002"}]})
    res = r.json()["resultados"][0]
    assert res["ok"] is False and res["tentar_depois"] is False and "já foi fechado" in res["erro"]


@pytest.mark.parametrize("caminho", ["/pdv/sw.js", "/pdv/manifest.webmanifest", "/pdv/offline",
                                     "/restaurante/terminal-sw.js",
                                     "/restaurante/manifest.webmanifest", "/health"])
def test_rotas_pwa_e_health_aceitam_head(caminho):
    from mooduo.web.app import app

    with TestClient(app) as c:
        get = c.get(caminho)
        head = c.head(caminho)
    assert get.status_code == 200
    assert head.status_code == 200, f"HEAD {caminho} -> {head.status_code}"
    assert head.content == b""
    assert head.headers["content-type"] == get.headers["content-type"]


def test_raiz_aceita_head_como_o_get():
    """Sonda de disponibilidade (monitor, borda) usa HEAD /: dava 405 e entrava nos Logs de erro (15/12/2026)."""
    from mooduo.web.app import app

    with TestClient(app) as c:
        get = c.get("/", follow_redirects=False)
        head = c.head("/", follow_redirects=False)
    assert get.status_code in (200, 302, 303, 307), get.status_code
    assert head.status_code == get.status_code, f"HEAD / -> {head.status_code}, GET / -> {get.status_code}"
    assert head.content == b""
