"""Segredos (CSC da NFC-e, tokens, senhas) nunca no payload do relay/outbox/central."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from mooduo import segredos
from mooduo.addons.mooduo_settings import models as S
from mooduo.orm import registry

CSC = "CSC-TESTE-ZZ9-NAO-VAZAR"


def _fora_do_outbox(env, valor: str) -> None:
    assert env.conn.execute("SELECT count(*) FROM sync_outbox WHERE payload::text LIKE %s", (f"%{valor}%",)).fetchone()[0] == 0


def test_csc_nao_vai_no_payload_do_outbox(make_env):
    with make_env("A") as env:
        S.set_values(env, {"fiscal.nfce_csc": CSC})
        ev = env.conn.execute(
            "SELECT payload FROM sync_outbox WHERE aggregate_type='settings.value' AND payload->>'key'='fiscal.nfce_csc'"
        ).fetchall()
        assert ev, "o evento da configuração deve existir (só sem o valor)"
        for (payload,) in ev:
            assert "value" not in payload and payload["valor_protegido"] is True
        _fora_do_outbox(env, CSC)
        assert S.get_value(env, "fiscal.nfce_csc") == CSC          # o nó continua usando o CSC localmente


def test_nenhum_segredo_de_configuracao_aparece_no_outbox(make_env):
    chaves = sorted(segredos.chaves_secretas())
    assert {"fiscal.nfce_csc", "restaurante.pix_token", "servicos.smtp_senha"} <= set(chaves)
    with make_env("A") as env:
        for k in chaves:
            S.set_values(env, {k: f"SEGREDO-{k}-xyz"})
        for k in chaves:
            _fora_do_outbox(env, f"SEGREDO-{k}-xyz")
        # o que não é segredo continua viajando normalmente
        assert "fiscal.nfce_id_csc" not in segredos.chaves_secretas()
        S.set_values(env, {"fiscal.nfce_id_csc": 7})
        p = env.conn.execute("SELECT payload FROM sync_outbox WHERE payload->>'key'='fiscal.nfce_id_csc'").fetchone()[0]
        assert p["value"] == 7 and "valor_protegido" not in p


def test_campos_de_cadastro_secretos_nao_sobem(make_env):
    for tipo, campos in segredos.CAMPOS_SEGREDO.items():
        assert tuple(registry[tipo]._sync_segredos) == campos, tipo        # tabela e classes não divergem
    with make_env("A") as env:
        env["core.parceiro"].create({"nome": "Cliente Segredo", "senha_venda_prazo": "SENHA-PRAZO-ZZ9"})
        _fora_do_outbox(env, "SENHA-PRAZO-ZZ9")
        p = env.conn.execute("SELECT payload FROM sync_outbox WHERE aggregate_type='core.parceiro' ORDER BY seq DESC LIMIT 1").fetchone()[0]
        assert "senha_venda_prazo" not in p and p["nome"] == "Cliente Segredo"


def test_token_embutido_na_ordem_de_servico_nao_sobe():
    payload = {"numero": "OS-1", "aprovacao_ids": [{"id": "a", "token": "TOK-ZZ9"}, {"id": "b", "token": None}],
               "item_ids": [{"descricao": "x"}]}
    novo, n = segredos.limpar_payload("svc.ordem", payload)
    assert n == 1 and "TOK-ZZ9" not in json.dumps(novo)
    assert novo["aprovacao_ids"][0] == {"id": "a"} and novo["item_ids"] == [{"descricao": "x"}]
    assert segredos.payload_tem_segredo("svc.ordem", payload) and not segredos.payload_tem_segredo("svc.ordem", novo)
    assert payload["aprovacao_ids"][0]["token"] == "TOK-ZZ9"          # o original não é alterado


def _inserir_evento_antigo(env, key, valor):
    """Evento como uma versão antiga do nó gravava: com o segredo em claro e o sha do payload em claro."""
    from mooduo.addons.mooduo_sync.models import canonical_json

    payload = {"key": key, "value": valor, "company_id": str(env.company_id)}
    sha = hashlib.sha256(canonical_json(payload).encode()).digest()
    return env.conn.execute(
        """INSERT INTO sync_outbox (event_id, idempotency_key, company_id, event_type, schema_version, aggregate_type,
               aggregate_id, aggregate_version, hlc, payload, payload_sha256, status, next_attempt_at)
           VALUES (%s, %s, %s, 'settings.value.alterado', 1, 'settings.value', %s, 1, 'h', %s, %s, 'pending', now())
           RETURNING seq""",
        (str(uuid.uuid4()), f"t:{uuid.uuid4()}", env.company_id, str(uuid.uuid4()), Jsonb(payload), sha)).fetchone()[0]


def test_relay_nao_envia_segredo_de_evento_antigo(make_env, monkeypatch):
    """Evento gravado antes desta versão, ainda pendente: o relay limpa o payload (e o sha) antes de enviar."""
    import httpx

    from mooduo.addons.mooduo_sync import models as Y

    enviados = []

    class _Resp:
        def __init__(self, ids):
            self._ids = ids

        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"event_id": i, "status": "acked"} for i in self._ids]}

    def _post(url, content=None, headers=None, timeout=None):
        corpo = json.loads(content)
        enviados.append(content)
        return _Resp([e["event_id"] for e in corpo["events"]])

    monkeypatch.setattr(httpx, "post", _post)
    with make_env("A") as env:
        seq = _inserir_evento_antigo(env, "fiscal.nfce_csc", CSC + "-ANTIGO")
        Y.relay_once(env.conn, "http://cloud:8090")
        assert enviados, "o relay deve ter enviado o lote"
        assert all((CSC + "-ANTIGO") not in c for c in enviados)
        p, sha = env.conn.execute("SELECT payload, payload_sha256 FROM sync_outbox WHERE seq = %s", (seq,)).fetchone()
        assert "value" not in p and p["valor_protegido"] is True
        assert bytes(sha) == hashlib.sha256(Y.canonical_json(p).encode()).digest()     # sha confere com o que saiu


def test_migracao_limpa_segredo_antigo_do_outbox(make_env):
    with make_env("A") as env:
        seq = _inserir_evento_antigo(env, "fiscal.nfce_csc", CSC + "-MIG")
        res = segredos.garantir(env.conn)
        assert "erro" not in res and res["outbox_limpos"] >= 1
        _fora_do_outbox(env, CSC + "-MIG")
        p = env.conn.execute("SELECT payload FROM sync_outbox WHERE seq = %s", (seq,)).fetchone()[0]
        assert "value" not in p and p["valor_protegido"] is True
        assert "erro" not in segredos.garantir(env.conn)                # idempotente


@pytest.fixture(scope="module")
def cloud():
    from cloud_stub.app import app

    from cloud_stub import app as C

    with TestClient(app) as c:
        with C.pool().connection() as pg:
            antes = {r[0] for r in pg.execute("SELECT event_id FROM cloud_inbox").fetchall()}
        yield c
        with C.pool().connection() as pg:      # a central de teste volta ao que era
            pg.execute("DELETE FROM cloud_aggregate_state WHERE last_event_id IN "
                       "(SELECT event_id FROM cloud_inbox WHERE NOT (event_id = ANY(%s)))", (list(antes),))
            pg.execute("DELETE FROM cloud_inbox WHERE NOT (event_id = ANY(%s))", (list(antes),))


def _evento(company, payload, tipo="settings.value"):
    from cloud_stub.app import canonical

    return {"event_id": str(uuid.uuid4()), "idempotency_key": f"t:{uuid.uuid4()}", "event_type": f"{tipo}.criado",
            "schema_version": 1, "company_id": company, "hlc": "h", "payload_sha256": hashlib.sha256(canonical(payload).encode()).hexdigest(),
            "aggregate": {"type": tipo, "id": str(uuid.uuid4()), "version": 1}, "payload": payload}


def test_receptores_recusam_segredo_no_payload(cloud):
    from mooduo.addons.mooduo_sync_receptor import receptor as R

    company = str(uuid.uuid4())
    ev = _evento(company, {"key": "fiscal.nfce_csc", "value": CSC, "company_id": company})
    r = cloud.post("/sync/v1/events:batch", json={"company_id": company, "events": [ev]}).json()["results"][0]
    assert r["status"] == "rejected" and "segredo" in r["reason"]
    ev2 = _evento(company, {"nome": "x", "senha_venda_prazo": "abc", "company_id": company}, tipo="core.parceiro")
    assert cloud.post("/sync/v1/events:batch", json={"company_id": company, "events": [ev2]}).json()["results"][0]["status"] == "rejected"
    assert R.ingest_one(None, company, None, ev)["reason"].startswith("segredo_no_payload")
    # configuração que não é segredo continua aceita
    ev3 = _evento(company, {"key": "geral.moeda", "value": "BRL", "company_id": company})
    assert cloud.post("/sync/v1/events:batch", json={"company_id": company, "events": [ev3]}).json()["results"][0]["status"] == "acked"


def test_central_limpa_segredo_antigo(cloud):
    from cloud_stub import app as C

    company, agg = str(uuid.uuid4()), str(uuid.uuid4())
    with C.pool().connection() as c:
        c.execute("""INSERT INTO cloud_aggregate_state (aggregate_type, aggregate_id, company_id, last_version, last_event_id, payload)
                     VALUES ('settings.value', %s, %s, 1, %s, %s)""",
                  (agg, company, str(uuid.uuid4()), Jsonb({"key": "fiscal.nfce_csc", "value": CSC})))
        assert C.limpar_segredos(c) >= 1
        n = c.execute("SELECT count(*) FROM cloud_aggregate_state WHERE payload::text LIKE %s", (f"%{CSC}%",)).fetchone()[0]
        assert n == 0
