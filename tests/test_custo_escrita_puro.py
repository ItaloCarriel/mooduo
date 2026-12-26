from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.orm import custo_escrita_lab as C
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM


def _modelo():
    return SimpleNamespace(env=SimpleNamespace(company_id="A", company_ids=["A", "B"]), _fields={
        n: SimpleNamespace(custom=n == "x_campo")
        for n in ("id", "nome", "preco_base", "valor_compra", "margem_varejo", "custo_varejo",
                  "x_campo", "company_id", "shared")
    })


def test_entrada_exige_direitos_independentes(monkeypatch):
    model = _modelo()
    direitos = set()
    monkeypatch.setattr(C, "_possui", lambda m, c: c in direitos)
    C.validar_entrada(model, {"nome": "Produto", "preco_base": 30})
    for vals in ({"valor_compra": 10}, {"margem_varejo": 50}, {"custo_varejo": 10},
                 {"x_campo": 10}, {"inexistente": 10}, {"company_id": "B"},
                 {"shared": True}, {"company_id": None}):
        with pytest.raises(AccessError):
            C.validar_entrada(model, vals)
    direitos.add(ALTERAR_CUSTO)
    C.validar_entrada(model, {"valor_compra": 10})
    with pytest.raises(AccessError):
        C.validar_entrada(model, {"margem_varejo": 50})
    direitos.update((VER_CUSTO, VER_MARGEM))
    C.validar_entrada(model, {"margem_varejo": 50})
    with pytest.raises(AccessError):
        C.validar_entrada(model, {"custo_varejo": 10})


def test_hook_nao_reautoriza_margem_derivada_mas_exige_custo(monkeypatch):
    model = _modelo()
    monkeypatch.setattr(C, "alterar_custo_parcial_no_lab", lambda e: False)
    C.validar_resultado_cost_inputs(model, {"preco_base": 30, "margem_varejo": 50})
    C.validar_resultado_cost_inputs(model, {"valor_compra": 20}, {"valor_compra": 20})
    with pytest.raises(AccessError):
        C.validar_resultado_cost_inputs(model, {"valor_compra": 25}, {"valor_compra": 20})
    with pytest.raises(AccessError):
        C.validar_resultado_cost_inputs(model, {"company_id": "B"})
    monkeypatch.setattr(C, "alterar_custo_parcial_no_lab", lambda e: True)
    C.validar_resultado_cost_inputs(model, {"valor_compra": 25}, {"valor_compra": 20})
