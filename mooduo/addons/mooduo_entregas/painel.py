"""Números do painel do app Entregas: o que falta entregar, o que falta receber e o que já passou da previsão.

Em aberto = carrinho pendente ou parcial (o cancelado e o concluído ficam de fora). Atrasado = em aberto com a previsão
de chegada (``frete_previsao``) antes de hoje. Os mesmos critérios dos filtros da lista (``views/entregas_views.xml``),
inclusive o mesmo "hoje" (o ``$hoje`` dos filtros), para o card e a lista mostrarem os mesmos carrinhos.
"""

from __future__ import annotations

from ...orm import Filter

EM_ABERTO = ("pendente", "parcial")


def resumo(env) -> dict:
    from ...orm.safe_api import _placeholder

    car = env["ped.carrinho"]
    aberto = Filter.in_("estado", list(EM_ABERTO))
    return {
        "a_entregar": car.search_count(Filter.and_(aberto, Filter.eq("tipo", "entrega"))),
        "a_receber": car.search_count(Filter.and_(aberto, Filter.eq("tipo", "recebimento"))),
        "atrasados": car.search_count(Filter.and_(aberto, Filter.lt("frete_previsao", _placeholder("$hoje", env)))),
    }
