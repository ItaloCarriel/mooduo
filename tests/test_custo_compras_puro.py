from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_compras_lab as C
from mooduo.orm.domain import Raw


def test_compras_projecao_escopo_e_revogacao(monkeypatch):
    a, b, x, y = [uuid4() for _ in range(4)]
    fields = {n: SimpleNamespace(column=True, custom=False) for n in
              ("id", "company_id", "quantidade", "preco_unitario", "x_preco")}
    rows = [{"id": x, "company_id": a, "quantidade": 2, "preco_unitario": 45, "x_preco": 45},
            {"id": y, "company_id": b, "quantidade": 3, "preco_unitario": 77, "x_preco": 77}]
    model = SimpleNamespace(_name=C.ITEM, env=SimpleNamespace(company_id=a), _fields=fields, ids=[x, y],
                            _select=lambda *_: rows)
    grant = False
    monkeypatch.setattr(C, "permitido", lambda _: grant)
    assert C.projetar(model) == [{"id": x, "company_id": a, "quantidade": 2},
                                  {"id": y, "company_id": b, "quantidade": 3}]
    with pytest.raises(AccessError):
        C.escopar(model, Filter.TRUE, soma="preco_unitario")
    grant = True
    assert C.projetar(model)[0]["preco_unitario"] == 45
    assert "preco_unitario" not in C.projetar(model)[1]
    assert C.escopar(model, Filter.TRUE, order="preco_unitario desc") == Filter.eq("company_id", a)
    for dom in (Raw("true"), Filter.eq("x_preco", 45)):
        with pytest.raises(AccessError):
            C.escopar(model, dom)
    grant = False
    assert all("preco_unitario" not in r for r in C.projetar(model))
    assert rows[0]["preco_unitario"] == 45 and rows[1]["preco_unitario"] == 77
