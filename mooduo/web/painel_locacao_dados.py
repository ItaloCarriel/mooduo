"""Indicadores do painel de Locação, com o mesmo recorte da lista de contratos."""
from datetime import timedelta

from .. import clock
from ..addons.mooduo_locacao.models import ESTADOS_CONTRATO
from ..orm import Filter


def _serie(contagens):
    total = sum(n for _, n, _ in contagens)
    if not total:
        return []
    return [
        {"rotulo": label, "valor": n, "numero": n, "pct": n * 100 / total, "href": href}
        for label, n, href in contagens
    ]


def dados(env, model, recorte, link):
    """Agrega por ORM, preservando filtros, regras de registros e empresas do usuário."""
    model = env[model] if isinstance(model, str) else model
    por_estado = {
        estado: model.search_count(Filter.and_(recorte, Filter.eq("estado", estado)))
        for estado, _ in ESTADOS_CONTRATO
    }
    cards = [
        {"titulo": "Contratos", "valor": model.search_count(recorte),
         "sub": "No recorte selecionado", "href": link(), "tom": "principal"},
        {"titulo": "Valor dos contratos", "valor": model.sum_of("total", recorte), "formato": "brl",
         "sub": "Total nominal no recorte, não representa recebimentos", "href": link(), "tom": "principal"},
    ]
    for estado, titulo, tom in (
        ("rascunho", "Em rascunho", "neutro"),
        ("assinado", "Assinados", "neutro"),
        ("em_andamento", "Em andamento", "sucesso"),
        ("encerrado", "Encerrados", "neutro"),
        ("cancelado", "Cancelados", "alerta"),
    ):
        cards.append({"titulo": titulo, "valor": por_estado[estado], "sub": "No recorte selecionado",
                      "href": link(estado=estado), "tom": tom})
    situacoes = _serie([(label, por_estado[estado], link(estado=estado)) for estado, label in ESTADOS_CONTRATO])
    hoje = clock.hoje(env)
    recentes = []
    for delta in range(6, -1, -1):
        dia = hoje - timedelta(days=delta)
        n = model.search_count(Filter.and_(recorte, Filter.eq("inicio", dia)))
        recentes.append((dia.strftime("%d/%m"), n, link(dia=dia.isoformat())))
    return {
        "cards": cards,
        "graficos": [
            {"titulo": "Contratos por situação", "tipo": "barra", "itens": situacoes},
            {"titulo": "Inícios nos últimos 7 dias (dentro do recorte)", "tipo": "linha", "itens": _serie(recentes)},
        ],
    }
