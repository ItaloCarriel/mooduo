"""Atomicidade documento + outbox e idempotência."""

import hashlib

import pytest
from psycopg import errors

from mooduo.addons.mooduo_sync.models import canonical_json
from mooduo.orm import Filter


def _count(env, table):
    return env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_create_batch_grava_um_evento_por_registro_na_mesma_transacao(make_env, companies):
    with make_env("A") as env:
        before = _count(env, "sync_outbox")
        rs = env["core.produto"].create_batch([{"sku": f"OB{i}", "nome": f"OB {i}"} for i in range(10)])
        evs = env["sync.outbox"].search(Filter.in_("aggregate_id", rs.ids))
        assert _count(env, "sync_outbox") == before + 10
        assert len(evs) == 10
        for e in evs:
            assert e.company_id == companies["A"]
            assert e.event_type == "core.produto.criado" and e.schema_version == 1
            assert e.idempotency_key == f"core.produto:{e.aggregate_id}:v1"
            assert e.event_id.version == 7
            assert bytes(e.payload_sha256) == hashlib.sha256(canonical_json(e.payload).encode()).digest()
            assert e.payload["company_id"] == str(companies["A"])


def test_falha_no_lote_desfaz_documentos_e_eventos(conn, make_env):
    with make_env("A") as env:
        before_p = _count(env, "core_produto")
        before_o = _count(env, "sync_outbox")
    with pytest.raises(errors.UniqueViolation):
        with make_env("A", rollback=False) as env:
            env["core.produto"].create_batch([
                {"sku": "ATOM-1", "nome": "ok"},
                {"sku": "PAO-FERM", "nome": "SKU repetido na A"},  # viola UNIQUE (company_id, sku)
            ])
    with make_env("A") as env:
        assert _count(env, "core_produto") == before_p
        assert _count(env, "sync_outbox") == before_o
        assert not env["core.produto"].search(Filter.eq("sku", "ATOM-1"))


def test_falha_na_outbox_desfaz_o_documento(make_env):
    """Se o evento não puder ser gravado, o documento também não fica."""
    with make_env("A") as env:
        before = _count(env, "core_produto")
    with pytest.raises(errors.UniqueViolation):
        with make_env("A", rollback=False) as env:
            p = env["core.produto"].create({"sku": "ATOM-2", "nome": "x"})
            # Força colisão de idempotency_key: reemite a mesma versão do agregado.
            from mooduo.addons.mooduo_sync.models import _outbox_hook

            _outbox_hook(p, "criado")
    with make_env("A") as env:
        assert _count(env, "core_produto") == before


def test_write_gera_evento_com_versao_nova(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "V1", "nome": "v1"})
        p.write({"preco_base": 10})
        keys = [e.idempotency_key for e in env["sync.outbox"].search(Filter.eq("aggregate_id", p.id), order="seq")]
        assert keys == [f"core.produto:{p.id}:v1", f"core.produto:{p.id}:v2"]


def test_produto_global_vai_para_outbox_da_empresa_que_criou(make_env, companies):
    with make_env("B") as env:
        p = env["core.produto"].create({"sku": "GLOB-1", "nome": "Global", "shared": True})
        assert p.shared and p.company_id is None
        e = env["sync.outbox"].search(Filter.eq("aggregate_id", p.id))
        assert e.company_id == companies["B"] and e.payload["company_id"] is None
