"""Celular (375 px): botões de ação do formulário quebram de linha e a grade de itens não alarga a página.

A verificação visual (largura da página = 375 px em Compras, Vendas e OS; botões todos visíveis) foi feita no navegador;
aqui fica o que protege a regra: ela vale só até 480 px e o CSS de tela larga continua como era.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "mooduo.css").read_text("utf-8")


def _blocos_480() -> list[str]:
    return [m.group(1) for m in re.finditer(r"@media \(max-width: 480px\) \{(.*?)\n\}", CSS, re.S)]


def test_regras_do_celular_estreito_ficam_so_na_media_query_de_480px():
    corpo = "\n".join(_blocos_480())
    assert re.search(r"\.o-statusbar-buttons \{[^}]*flex-wrap: wrap", corpo)
    assert re.search(r"\.o-control-panel \.o-form-buttons \{[^}]*flex-wrap: wrap", corpo)
    assert re.search(r"\.o-grid \{[^}]*position: relative", corpo)


def test_css_de_tela_larga_nao_mudou():
    fora = re.sub(r"@media \(max-width: 480px\) \{.*?\n\}", "", CSS, flags=re.S)
    assert ".o-statusbar-buttons { display: flex; align-items: center; gap: 8px; }" in fora
    assert ".o-grid { margin: 6px 0 4px; overflow-x: auto; }" in fora
    assert "flex-wrap: wrap" not in re.search(r"\.o-statusbar-buttons \{[^}]*\}", fora).group(0)
    assert "position: relative" not in re.search(r"\.o-grid \{[^}]*\}", fora).group(0)
