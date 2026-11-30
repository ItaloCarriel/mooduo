"""Trilha (breadcrumbs): item do meio sem URL não vira href="None" (log 280, /estoque/None)."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def _html(items) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters.setdefault("dt", lambda v, *a, **k: v)  # _ui.html declara o filtro em outro macro
    return env.from_string('{% from "_ui.html" import breadcrumbs %}{{ breadcrumbs(items) }}').render(items=items)


def test_item_do_meio_sem_url_nao_gera_href_none():
    """Como em estoque_lancar.html: (Estoque, /estoque), (nome do item, None), (Registrar saída, None)."""
    html = _html([("Estoque", "/estoque"), ("Ração X", None), ("Registrar saída", None)])
    assert 'href="None"' not in html
    assert "href='None'" not in html
    assert '<a href="/estoque">Estoque</a>' in html
    assert ">Ração X</li>" in html
    assert "<a" not in html[html.find("Ração X") - 40 : html.find("Ração X")]
    assert ">Registrar saída</li>" in html
    assert 'aria-current="page"' in html


def test_url_vazia_tambem_nao_vira_link():
    html = _html([("Estoque", "/estoque"), ("Item", ""), ("Saída", None)])
    assert 'href=""' not in html
    assert 'href="None"' not in html
    assert '<a href="/estoque">Estoque</a>' in html
    assert ">Item</li>" in html


def test_passos_com_url_continuam_sendo_link():
    html = _html([("Estoque", "/estoque"), ("Movimentos", "/estoque/movimentos"), ("Detalhe", None)])
    assert '<a href="/estoque">Estoque</a>' in html
    assert '<a href="/estoque/movimentos">Movimentos</a>' in html
    assert ">Detalhe</li>" in html
    assert 'aria-current="page"' in html
