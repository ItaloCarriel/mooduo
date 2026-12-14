"""Celular em pé (~378 px): a grade da tela inicial mostra 4 ícones por linha.

Aprovado pelo Italo em 04/12 ("Isso, aprovado"). A regra vale só até 700 px e só na home;
acima disso a grade e o ícone de 56 px (lote de design) continuam como eram.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "mooduo.css").read_text("utf-8")

BLOCO = re.compile(r"@media \(max-width: 700px\) \{\s*body\.o-home \.o-home-menu.*?\n\}", re.S)


def test_home_no_celular_tem_quatro_colunas_fixas():
    m = BLOCO.search(CSS)
    assert m, "bloco de 700 px da home não encontrado"
    corpo = m.group(0)
    assert "body.o-home .o-apps { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 20px 4px; }" in corpo
    assert "auto-fill" not in corpo
    assert re.search(r"body\.o-home \.o-apps \.o-app \{[^}]*width: 100%", corpo)
    assert re.search(r"body\.o-home \.o-apps \.o-caption \{[^}]*max-width: 100%", corpo)
    assert "body.o-home .o-app .o-app-icon { width: 52px; height: 52px; }" in corpo  # ícone menor no celular


def test_grade_e_icone_fora_do_celular_nao_mudaram():
    fora = BLOCO.sub("", CSS)
    assert (
        ".o-apps { display: grid; grid-template-columns: repeat(auto-fill, minmax(116px, 1fr)); gap: 28px 12px; justify-items: center; }"
        in fora
    )
    assert "width: 116px; padding: 10px 4px 8px;" in fora
    assert ".o-app .o-app-icon { width: 56px; height: 56px;" in fora
    assert "body.o-home .o-apps" not in fora
