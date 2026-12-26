from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_estoque_lab as E
from mooduo.orm.domain import Raw


def test_escopo_movimento_sem_zerar_custo(monkeypatch):
    a, b, x, y = [uuid4() for _ in range(4)]
    fields = {n: SimpleNamespace(column=True, custom=False)
              for n in ("id", "company_id", "quantidade", "custo_unitario", "x_custo")}
    rows = [{"id": x, "company_id": a, "quantidade": 2, "custo_unitario": 14, "x_custo": 14},
            {"id": y, "company_id": b, "quantidade": 3, "custo_unitario": 19, "x_custo": 19}]
    model = SimpleNamespace(env=SimpleNamespace(company_id=a), _fields=fields, ids=[x, y],
                            _select=lambda *_: rows)
    rights = set()
    monkeypatch.setattr(E, "leitura_economica_parcial_no_lab", lambda _, c: c in rights)
    for grant in (None, E.VALORIZACAO, E.VER_CUSTO):
        if grant:
            rights.add(grant)
        projetado = E.projetar(model)
        assert all("x_custo" not in r for r in projetado)
        assert projetado[1]["quantidade"] == 3 and "custo_unitario" not in projetado[1]
        if grant != E.VER_CUSTO:
            assert "custo_unitario" not in projetado[0]
            with pytest.raises(AccessError):
                E.escopar(model, Filter.TRUE, soma="custo_unitario")
        else:
            assert projetado[0]["custo_unitario"] == 14
            assert E.escopar(model, Filter.TRUE, soma="custo_unitario") == Filter.eq("company_id", a)
        with pytest.raises(AccessError):
            E.escopar(model, Raw("true"))
        with pytest.raises(AccessError):
            E.escopar(model, Filter.eq("x_custo", 14))
    assert rows[0]["custo_unitario"] == 14 and rows[1]["custo_unitario"] == 19
