"""Bug #234/#235: baixar o TXT do SPED dava 500 — ``TypeError: 'UUID' object is not iterable``.

A rota recebe ``geracao_id: uuid.UUID`` e chamava ``browse(geracao_id)``; o ``browse`` só aceitava lista.
Agora um id só (``uuid.UUID`` ou texto) também vale, e ``None``/lista vazia devolvem conjunto vazio."""

from __future__ import annotations

import uuid

import pytest


def test_browse_aceita_um_id_so(make_env):
    with make_env("A") as env:
        P = env["core.produto"]
        p = P.create({"sku": "BRW-001", "nome": "browse um id"})
        pid = p.id
        assert isinstance(pid, uuid.UUID)
        for arg in (pid, str(pid), [pid], [str(pid)], (pid,)):
            rec = P.browse(arg)
            assert len(rec) == 1 and rec.id == pid, arg
        assert len(P.browse(None)) == 0
        assert len(P.browse([])) == 0
        assert len(P.browse(uuid.UUID(int=0))) == 0     # id inexistente: vazio, não erro


def test_browse_id_invalido_continua_recusado(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            env["core.produto"].browse("nao-e-uuid")
