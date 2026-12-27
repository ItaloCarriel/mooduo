from datetime import date
from decimal import Decimal

import pytest
from starlette.datastructures import QueryParams

from mooduo.orm import AccessError
from mooduo.web.custo_compras_painel_lab import agregar, validar_parametros


def test_agregados_apenas_do_recorte_projetado():
    rs = [
        {"estado": "rascunho", "data": date(2026, 12, 20), "total": Decimal("10.50")},
        {"estado": "confirmado", "data": date(2026, 12, 21), "total": Decimal("29.20")},
        {"estado": "faturado", "data": date(2026, 12, 21), "total": Decimal("21.30")},
    ]
    d = agregar(rs)
    assert d["cards"][0]["valor"] == 3
    assert d["cards"][1]["valor"] == 1
    assert d["cards"][2]["valor"] == Decimal("61.00")
    assert d["cards"][3]["valor"] == Decimal("50.50")
    assert d["graficos"][1]["itens"][-1]["valor"] == 2
    assert all("href" not in c for c in d["cards"])
    assert agregar([])["cards"][2]["valor"] == 0


def test_recusa_valor_omitido_e_filtros_nao_revisados():
    with pytest.raises(AccessError):
        agregar([{"estado": "rascunho"}])
    validar_parametros(QueryParams("periodo=todos&estado=rascunho"))
    for q in ("produto=123", "periodo=mes&periodo=todos", "periodo=semvalor", "de=2026-99-99", "estado=desconhecido"):
        with pytest.raises(AccessError):
            validar_parametros(QueryParams(q))
