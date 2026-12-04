"""Home: a logo da Mooduo e o slogan não aparecem no celular.

Pedido do Italo em 04/12: "A LOGO DA MODOO NAO PODE APARECER QUANDO FOR MOBILE".
Até 700 px (o mesmo corte da grade de 4 colunas) o bloco some; no desktop continua igual.
"""

from __future__ import annotations

import re
from pathlib import Path

HOME = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates" / "home.html").read_text("utf-8")


def test_home_tem_logo_e_slogan():
    assert '<div class="o-home-brand">' in HOME
    assert 'aria-label="Mooduo"' in HOME
    assert "Acompanhando seu sucesso!" in HOME


def test_logo_some_ate_700px():
    m = re.search(r"@media \(max-width: 700px\) \{\s*\.o-home-brand \{ display: none; \}\s*\}", HOME)
    assert m, "a logo precisa ficar escondida até 700 px"


def test_desktop_continua_com_logo_fixa_no_canto():
    assert re.search(
        r"@media \(min-width: 1360px\) \{\s*\.o-home-brand \{ position: fixed; left: 32px; bottom: 28px;", HOME
    )
    base = re.search(r"\n\s{4}\.o-home-brand \{([^}]*)\}", HOME).group(1)
    assert "display: flex" in base and "display: none" not in base
