import uuid
from datetime import timezone

import pytest

from mooduo import clock
from mooduo.orm import DomainError, Filter
from mooduo.orm.domain import compile_domain
from mooduo.uuid7 import uuid7, uuid7_timestamp_ms


def test_uuid7_versao_e_ordem():
    ids = [uuid7() for _ in range(2000)]
    assert all(u.version == 7 and u.variant == uuid.RFC_4122 for u in ids)
    assert ids == sorted(ids), "UUIDv7 precisa ser monotônico no processo"
    assert abs(uuid7_timestamp_ms(ids[0]) - clock.now().timestamp() * 1000) < 5000


def test_clock_now_tem_fuso():
    assert clock.now().tzinfo is timezone.utc


def test_filtros_tipados_compilam_parametrizados():
    sql_, params = compile_domain(
        Filter.and_(Filter.eq("nome", "x'; DROP TABLE t;--"), Filter.in_("id", [uuid7()])),
        {"nome": "text", "id": "uuid"},
    )
    assert "DROP" not in sql_ and "%s" in sql_
    assert params[0].startswith("x'")


def test_filtro_string_rejeitado_e_campo_desconhecido():
    with pytest.raises(DomainError):
        compile_domain("[('nome','=','x')]", {"nome": "text"})
    with pytest.raises(DomainError):
        compile_domain(Filter.eq("senha", 1), {"nome": "text"})
    with pytest.raises(DomainError):
        Filter.eq("nome; drop", 1)


def test_search_com_filtro_e_display_name(make_env):
    with make_env("A") as env:
        prods = env["core.produto"].search(Filter.ilike("nome", "café"))
        assert [p.display_name for p in prods] == ["[CAFE-250] Café 250g"]
        c = env.company
        assert c.display_name.startswith("Empresa A") and "/0001-" in c.display_name


def test_create_batch_gera_ids_uuid7_e_colunas_de_sync(make_env):
    with make_env("A") as env:
        rs = env["core.produto"].create_batch([{"sku": f"T{i}", "nome": f"Teste {i}"} for i in range(50)])
        assert len(rs) == 50
        for p in rs:
            assert p.id.version == 7
            assert p.company_id == env.company_id and p.shared is False
            assert p.version == 1 and p.sync_status == "pending" and p.origin_node_id == env.node_id
            assert p.hlc.endswith("-n1")


def test_create_batch_rejeita_dict_e_campos_invalidos(make_env):
    with make_env("A") as env:
        with pytest.raises(TypeError):
            env["core.produto"].create_batch({"sku": "x", "nome": "y"})
        with pytest.raises(ValueError, match="desconhecidos"):
            env["core.produto"].create({"sku": "x", "nome": "y", "inexistente": 1})
        with pytest.raises(ValueError, match="somente leitura"):
            env["core.produto"].create({"sku": "x", "nome": "y", "version": 99})
        with pytest.raises(ValueError, match="obrigatório"):
            env["core.produto"].create({"sku": "x"})


def test_write_incrementa_versao_e_archive(make_env):
    with make_env("A") as env:
        p = env["core.produto"].create({"sku": "W1", "nome": "Antes"})
        p.write({"nome": "Depois"})
        assert p.nome == "Depois" and p.version == 2 and p.display_name == "[W1] Depois"
        p.archive()
        assert not env["core.produto"].search(Filter.eq("sku", "W1"))
