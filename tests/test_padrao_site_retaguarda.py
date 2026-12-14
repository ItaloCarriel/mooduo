"""L3b: retaguarda do Site sem estilo inline; cartão e controles com os tokens de canto do Mooduo."""
from pathlib import Path

T = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"
CSS = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "site_admin.css"
TELAS = ["site_inicio.html", "site_definicoes.html", "site_menu.html", "site_redirecionamento.html"]


def test_telas_do_site_sem_style_inline_e_com_o_css_da_retaguarda():
    for nome in TELAS:
        txt = (T / nome).read_text(encoding="utf-8")
        assert "style=" not in txt, nome
        assert "/static/site_admin.css" in txt, nome
    cfg = (T / "_site_config.html").read_text(encoding="utf-8")
    assert cfg.count("style=") == 2 and cfg.count('style="--swatch:') == 2      # só a cor de cada amostra


def test_css_da_retaguarda_usa_tokens_de_canto():
    css = CSS.read_text(encoding="utf-8")
    assert ".site-modelo {" in css and "border-radius: var(--radius-l)" in css
    assert "max-width: none" in css                                              # prévia de 1280 px escalada
    import re
    assert not re.search(r"border-radius:\s*\d+px", css)
