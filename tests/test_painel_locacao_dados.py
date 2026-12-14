"""A fonte de Locação aplica o mesmo recorte em todos os agregados e usa links auditáveis."""
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from mooduo.orm import Filter
from mooduo.orm.domain import And, Cond, TrueNode
from mooduo.web import painel_locacao_dados as painel


def _match(node, row):
    if isinstance(node, TrueNode):
        return True
    if isinstance(node, And):
        return all(_match(item, row) for item in node.items)
    assert isinstance(node, Cond) and node.op == "eq"
    return row[node.field] == node.value


class Contratos:
    """Espião com visibilidade limitada à empresa A, como o model real apresenta ao painel."""

    def __init__(self, rows):
        self.rows = [r for r in rows if r["company_id"] == "A"]
        self.consultas = []

    def search_count(self, domain):
        self.consultas.append(domain)
        return sum(_match(domain, r) for r in self.rows)

    def sum_of(self, field, domain):
        self.consultas.append(domain)
        return sum((r[field] or Decimal(0) for r in self.rows if _match(domain, r)), Decimal(0))


def _row(estado, total, *, company="A", cliente="X", dia=date(2026, 12, 9)):
    return {"company_id": company, "cliente_id": cliente, "estado": estado, "total": total, "inicio": dia}


def _link(**extras):
    return "/locacao/contratos?" + urlencode({"responsavel": "X", **extras})


def test_dados_aplica_recorte_na_contagem_e_soma(monkeypatch):
    monkeypatch.setattr(painel.clock, "hoje", lambda env: date(2026, 12, 11))
    rows = [
        _row("rascunho", Decimal("20.25")), _row("em_andamento", Decimal("100.10")),
        _row("rascunho", None, dia=date(2026, 1, 1)),
        _row("assinado", Decimal("400"), cliente="Y"), _row("cancelado", Decimal("50"), company="B"),
    ]
    model = Contratos(rows)
    result = painel.dados(None, model, Filter.eq("cliente_id", "X"), _link)
    cards = {card["titulo"]: card for card in result["cards"]}
    assert cards["Contratos"]["valor"] == 3
    assert cards["Valor dos contratos"]["valor"] == Decimal("120.35")
    assert cards["Valor dos contratos"]["formato"] == "brl"
    assert cards["Em rascunho"]["valor"] == 2
    assert cards["Em andamento"]["href"] == "/locacao/contratos?responsavel=X&estado=em_andamento"
    assert cards["Cancelados"]["valor"] == 0
    por_situacao, recentes = result["graficos"]
    assert sum(item["numero"] for item in por_situacao["itens"]) == 3
    assert sum(item["numero"] for item in recentes["itens"]) == 2
    assert next(item for item in recentes["itens"] if item["rotulo"] == "09/12")["href"].endswith("dia=2026-12-09")
    assert all(
        not _match(query, _row("rascunho", Decimal("1"), cliente="Y"))
        for query in model.consultas
    )


def test_dados_nao_inventa_atividade_em_recorte_vazio(monkeypatch):
    monkeypatch.setattr(painel.clock, "hoje", lambda env: date(2026, 12, 11))
    model = Contratos([_row("assinado", Decimal("5"), cliente="Y")])
    result = painel.dados(None, model, Filter.eq("cliente_id", "X"), _link)
    assert all(card["valor"] == 0 for card in result["cards"])
    assert all(grafico["itens"] == [] for grafico in result["graficos"])
