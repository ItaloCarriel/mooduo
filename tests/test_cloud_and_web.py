"""Relay nó → nuvem (stub) idempotente e fumaça da interface web."""

import pytest
from fastapi.testclient import TestClient

from mooduo.orm import Filter


@pytest.fixture(scope="module")
def cloud():
    from cloud_stub.app import app

    with TestClient(app) as c:
        yield c


def _post_via(client):
    import httpx

    def fake_post(url, content, headers, timeout):
        r = client.post("/sync/v1/events:batch", content=content, headers=headers)
        return httpx.Response(r.status_code, content=r.content, request=httpx.Request("POST", url))

    return fake_post


def test_relay_envia_e_reenvio_e_idempotente(conn, cloud, monkeypatch, make_env):
    from mooduo.addons.mooduo_sync import models as sync

    monkeypatch.setattr(sync.httpx, "post", _post_via(cloud))
    res = sync.relay_once(conn, "http://cloud")
    assert res["erro"] is None and res["enviados"] >= 20 and res["rejected"] == 0
    total = cloud.get("/health").json()["events"]
    assert total == res["acked"] + res["duplicate"]
    # Nada pendente; produtos marcados como sincronizados
    with make_env("A", allowed="ABC") as env:
        assert env["sync.outbox"].search_count(Filter.eq("status", "pending")) == 0
        assert env["core.produto"].search_count(Filter.eq("sync_status", "pending")) == 0
    # Reenvio forçado do mesmo lote: nuvem responde duplicate e não duplica
    with conn.transaction():
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                     ("{" + ",".join(str(r[0]) for r in conn.execute("SELECT id FROM core_company")) + "}",))
        conn.execute("UPDATE sync_outbox SET status='pending', next_attempt_at=now()")
    res2 = sync.relay_once(conn, "http://cloud")
    assert res2["duplicate"] == res2["enviados"] and res2["acked"] == 0
    assert cloud.get("/health").json()["events"] == total


def test_nuvem_rejeita_company_mismatch(cloud):
    ev = {"event_id": "01936b2e-7c4a-7d10-9a3e-5f2c1e0b9a11", "idempotency_key": "k:1", "event_type": "x",
          "schema_version": 1, "company_id": "01936b2e-0000-7000-8000-00000000000a",
          "aggregate": {"type": "core.produto", "id": "01936b2e-7c4a-7d10-9a3e-5f2c1e0b9a12", "version": 1},
          "hlc": "1-0-n1", "payload": {"company_id": "01936b2e-0000-7000-8000-00000000000b"}, "payload_sha256": ""}
    r = cloud.post("/sync/v1/events:batch", json={"company_id": ev["company_id"], "events": [ev]}).json()
    assert r["results"][0]["status"] == "rejected" and "company_mismatch" in r["results"][0]["reason"]


def test_relay_sem_internet_mantem_pendente(conn, monkeypatch, make_env):
    from mooduo.addons.mooduo_sync import models as sync

    with make_env("C", rollback=False) as env:
        p = env["core.produto"].create({"sku": "OFF-1", "nome": "Criado offline"})
    def boom(*a, **k):
        raise sync.httpx.ConnectError("sem rede")
    monkeypatch.setattr(sync.httpx, "post", boom)
    res = sync.relay_once(conn, "http://cloud")
    assert res["erro"] and "sem rede" in res["erro"]
    with make_env("C") as env:
        e = env["sync.outbox"].search(Filter.eq("aggregate_id", p.id))
        assert e.status == "pending" and e.attempts == 1 and "sem rede" in e.last_error


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_health(web):
    h = web.get("/health").json()
    assert h["status"] == "ok" and h["modules_installed"] == 2


def test_login_troca_de_empresa_e_paginas(web):
    assert web.get("/produtos", follow_redirects=False).status_code == 303
    r = web.post("/login", data={"login": "bruno", "senha": "errada"})
    assert "incorretos" in r.text
    r = web.post("/login", data={"login": "admin", "senha": "mooduo"})
    assert r.status_code == 200 and "Olá" in r.text
    for path in ["/", "/produtos", "/produtos/novo", "/produtos/lote", "/clientes", "/clientes/novo",
                 "/sincronizacao", "/sincronizacao?ver=todos", "/modulos"]:
        assert web.get(path).status_code == 200, path
    assert "Pão de fermentação" in web.get("/produtos").text
    assert "Pizza" not in web.get("/produtos").text
    status = web.get("/api/sync-status").json()
    assert status["kind"] in {"ok", "syncing", "local", "error"}
    mods = web.get("/api/modulos").json()["modulos"]
    assert [m["name"] for m in mods][:2] == ["mooduo_core", "mooduo_sync"]


def test_criar_produto_pela_tela_e_lote(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.post("/produtos", data={"nome": "Bolo de fubá", "sku": "bolo-fuba", "preco": "15,00"})
    assert "Bolo de fubá" in r.text and "salvo" in r.text
    r = web.post("/produtos", data={"nome": "Outro", "sku": "BOLO-FUBA"})
    assert "Já existe um produto com esse SKU" in r.text
    r = web.post("/produtos/lote", data={"texto": "L1; Lote um; 1,00\nL2; Lote dois; 2,50; 19059090"})
    assert "2 produtos salvos" in r.text
    r = web.post("/produtos/lote", data={"texto": "L3; ok; 1\nL1; repetido; 1"})
    assert "Nada foi salvo" in r.text
    assert "Nenhum produto encontrado" in web.get("/produtos?q=L3").text
    pend = web.get("/api/outbox?status=pending").json()["events"]
    assert any(e["payload"]["sku"] == "BOLO-FUBA" for e in pend)
