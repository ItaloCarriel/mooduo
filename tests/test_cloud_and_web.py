"""Relay nó → nuvem (stub) idempotente e fumaça da interface web."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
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
    while True:                                      # o relay manda um lote (500) por chamada: esvazia a fila inteira
        mais = sync.relay_once(conn, "http://cloud")
        if not mais["enviados"]:
            break
        assert mais["erro"] is None and mais["rejected"] == 0
        for k in ("enviados", "acked", "duplicate"):
            res[k] += mais[k]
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
    res = sync.relay_once(conn, "http://cloud", batch_size=100000)   # lote grande: o evento do produto não pode ficar fora do primeiro lote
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
    assert h["status"] == "ok" and h["modules_installed"] >= 13      # cresce a cada módulo novo (frete, serviços…)


def test_login_troca_de_empresa_e_paginas(web):
    assert web.get("/produtos", follow_redirects=False).status_code == 303
    r = web.post("/login", data={"login": "bruno", "senha": "errada"})
    assert "incorretos" in r.text
    r = web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    assert r.status_code == 200 and "Olá" in r.text
    for path in ["/", "/produtos", "/produtos/novo", "/produtos/lote", "/clientes", "/clientes/novo",
                 "/sincronizacao", "/sincronizacao?ver=todos", "/modulos"]:
        assert web.get(path).status_code == 200, path
    assert "Pão de fermentação" in web.get("/produtos").text
    assert "Pizza" not in web.get("/produtos").text
    status = web.get("/api/sync-status").json()
    assert status["kind"] in {"ok", "syncing", "local", "error"}
    mods = web.get("/api/modulos").json()["modulos"]
    assert mods[0]["name"] == "mooduo_core"
    assert {m["name"] for m in mods if m["state"] == "installed"} >= {
        "mooduo_core", "mooduo_settings", "mooduo_studio", "mooduo_sync", "mooduo_catalogo", "mooduo_clientes",
        "mooduo_dfe", "mooduo_entrada", "mooduo_financeiro", "mooduo_fatura", "mooduo_fiscal_br"}


def test_criar_produto_pela_tela_e_lote(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.post("/produtos", data={"nome": "Bolo de fubá", "sku": "bolo-fuba", "preco_base": "15,00"})
    assert "Bolo de fubá" in r.text and "salvo" in r.text
    r = web.post("/produtos", data={"nome": "Outro", "sku": "BOLO-FUBA"})
    assert "Já existe um produto com esse código" in r.text
    r = web.post("/produtos/lote", data={"texto": "L1; Lote um; 1,00\nL2; Lote dois; 2,50; 19059090"})
    assert "2 produtos salvos" in r.text
    r = web.post("/produtos/lote", data={"texto": "L3; ok; 1\nL1; repetido; 1"})
    assert "Nada foi salvo" in r.text
    assert "Nenhum produto encontrado" in web.get("/produtos?q=L3").text
    pend = web.get("/api/outbox?status=pending").json()["events"]
    assert any(e["payload"]["sku"] == "BOLO-FUBA" for e in pend)


# ---------------------------------------------------------------------------
# Cliente web no estilo Odoo 19: grade de apps, control panel, list/kanban, form
# ---------------------------------------------------------------------------
def _ids_from(html: str, prefix: str) -> list[str]:
    import re

    return list(dict.fromkeys(re.findall(prefix + r"/([0-9a-f-]{36})", html)))


def test_grade_de_apps_e_navbar(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    home = web.get("/").text
    for app_name in ["Catálogo", "Clientes", "Apps", "PDV Varejo", "Restaurante", "Serviços"]:
        assert app_name in home, app_name
    assert 'data-app="sincronizacao"' not in home        # Sincronização fica em Configurações (e na pílula do cabeçalho)
    assert 'href="/pdv"' in home and 'class="o-app" href="/pdv"' in home
    caixa = web.get("/pdv")
    assert caixa.status_code == 200 and "Abrir" in caixa.text
    assert 'class="o-app" href="/produtos"' in home and "o-systray" in home and "Sair" in home
    painel = web.get("/produtos/painel")
    assert painel.status_code == 200 and 'aria-label="Ver como lista"' in painel.text
    lista = web.get("/produtos").text
    assert "o-menu-brand" in lista and "Catálogo" in lista and "Cadastrar vários" in lista
    assert "o-control-panel" in lista and "Novo" in lista and "o-switch-view" in lista
    assert "/design/mooduo.css" in lista and web.get("/design/tokens/colors.css").status_code == 200


def test_busca_filtros_agrupamento_e_kanban(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.get("/produtos?f=compartilhados")
    assert r.status_code == 200 and "Compartilhados" in r.text
    assert "Todas as empresas" in r.text
    r = web.get("/produtos?g=empresa")
    assert "o-group-header" in r.text
    r = web.get("/produtos?view=kanban")
    assert "o-kanban-record" in r.text
    assert "o-kanban-record" in web.get("/produtos").text   # a visão escolhida fica lembrada
    web.get("/produtos?view=list")
    r = web.get("/clientes?view=kanban&g=empresa")   # agrupar por nuvem saiu da interface (design sem estética cloud)
    assert r.status_code == 200 and "o-kanban-group" in r.text
    assert web.get("/sincronizacao?ver=todos&g=situacao").status_code == 200
    assert "o-kanban-record" in web.get("/modulos?view=kanban").text
    assert "Em breve" in web.get("/modulos?f=em_breve").text


def test_form_edita_produto_e_mostra_historico(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.post("/produtos", data={"nome": "Pão de queijo", "sku": "PQ-1", "preco_base": "4,50", "uom": "un"})
    assert r.status_code == 200 and "Pão de queijo" in r.text and "o-form-sheet" in r.text
    pid = str(r.url).rsplit("/", 1)[-1]
    ncm = _ids_from(web.get("/catalogo/ncm?q=19059090").text, "/catalogo/ncm")[0]
    r = web.post(f"/produtos/{pid}", data={"nome": "Pão de queijo grande", "sku": "PQ-1", "preco_base": "6,00",
                                           "uom": "un", "ncm_id": ncm})
    assert "salvo" in r.text
    assert "Pão de queijo grande" in r.text and "R$ 6,00" in r.text and "Produto alterado" in r.text
    # salvar sem mudanças não gera evento novo. Reenvia os selects como o navegador: com o NCM, o cadastro preenche
    # os CSTs de PIS/COFINS/IPI pelo regime, e um POST parcial os zeraria (e o cadastro os preencheria de novo)
    import re

    selects = dict(re.findall(r'<select id="f-(\w+)" name="\1"[^>]*>(?:(?!</select>).)*?<option value="([^"]*)" selected', r.text, re.S))
    before = len(web.get("/api/outbox?status=pending").json()["events"])
    r = web.post(f"/produtos/{pid}", data={**selects, "nome": "Pão de queijo grande", "sku": "PQ-1", "preco_base": "6,00",
                                           "uom": "un", "ncm_id": ncm})
    assert "Nada mudou" in r.text
    assert len(web.get("/api/outbox?status=pending").json()["events"]) == before
    r = web.post(f"/produtos/{pid}", data={"nome": "x", "sku": "PQ-1", "ncm_id": "123"})
    assert "NCM: escolha uma opção da lista" in r.text and "Não foi salvo" in r.text


def test_form_de_outra_empresa_nao_abre(web):
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    ids_b = _ids_from(web.get("/produtos?f=minha&view=list").text, "/produtos")
    assert ids_b
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.get(f"/produtos/{ids_b[0]}")
    assert "não está disponível nesta empresa" in r.text
    r = web.post(f"/produtos/{ids_b[0]}", data={"nome": "invasão", "sku": "X"})
    assert "Você não tem acesso" in r.text


def test_arquivar_em_lote_e_editar_cliente(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    web.post("/produtos/lote", data={"texto": "ARQ-1; Arquivar um; 1\nARQ-2; Arquivar dois; 2"})
    ids = _ids_from(web.get("/produtos?q=ARQ-&view=list").text, "/produtos")
    assert len(ids) == 2
    r = web.post("/produtos/arquivar", data={"ids": ids, "back": "/produtos"})
    assert "2 produtos arquivados" in r.text
    assert "Nenhum produto encontrado" in web.get("/produtos?q=ARQ-").text
    r = web.post("/clientes", data={"nome": "Maria Teste", "telefone": "(92) 98888-0000"})
    cid = str(r.url).rsplit("/", 1)[-1]
    r = web.post(f"/clientes/{cid}", data={"nome": "Maria Teste", "telefone": "(92) 97777-0000",
                                           "email": "maria@example.com"})
    assert "salvo" in r.text and "97777" in r.text and "Cliente alterado" in r.text
    r = web.post(f"/clientes/{cid}/arquivar")
    assert "1 cliente arquivado" in r.text
