"""Tela inicial sem o botão da grade de apps (canto superior esquerdo).

Pedido do Italo em 04/12: "remova esse botao de menu da tela inicial, desnecessario ter".
A home já é a grade de apps; nas outras telas o botão continua.
"""

from __future__ import annotations

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "mooduo" / "web" / "static" / "mooduo.css").read_text("utf-8")
BASE = (RAIZ / "mooduo" / "web" / "templates" / "base.html").read_text("utf-8")
HOME = (RAIZ / "mooduo" / "web" / "templates" / "home.html").read_text("utf-8")


def test_botao_escondido_so_na_home():
    assert "body.o-home .o-navbar .o-menu-toggle { display: none; }" in CSS
    assert '{% block body_class %}o-home{% endblock %}' in HOME


def test_botao_continua_nas_outras_telas():
    assert 'class="o-menu-toggle" href="/"' in BASE
    for linha in CSS.splitlines():
        if ".o-menu-toggle" in linha and "display: none" in linha:
            assert linha.lstrip().startswith("body.o-home "), linha
