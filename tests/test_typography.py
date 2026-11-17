"""Tipografia do Design System: Inter única (auto-hospedada), sem Sora/Plex, números tabulares."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "mooduo_design"
WEB = ROOT / "mooduo" / "web"


def test_inter_self_hosted_and_declared():
    css = (DESIGN / "tokens" / "typography.css").read_text(encoding="utf-8")
    font = DESIGN / "assets" / "fonts" / "InterVariable.woff2"
    assert font.is_file() and font.read_bytes()[:4] == b"wOF2"
    assert (DESIGN / "assets" / "fonts" / "Inter-LICENSE.txt").is_file()
    assert "@font-face" in css and "InterVariable.woff2" in css
    assert '--mooduo-font-family:  "Inter"' in css
    assert "--mooduo-fs-h1: 1.5rem" in css and "--mooduo-fs-body: 0.8125rem" in css


def test_no_old_fonts_or_cdn_in_ui():
    files = list(DESIGN.rglob("*.css")) + list(DESIGN.rglob("*.svg")) + [WEB / "static" / "mooduo.css",
             WEB / "templates" / "base.html", ROOT / "docs" / "design-system" / "preview.html"]
    for f in files:
        txt = f.read_text(encoding="utf-8")
        assert "Sora" not in txt and "IBM Plex" not in txt, f
        assert "fonts.googleapis.com" not in txt, f


def test_tabular_numbers_on_money_and_numeric():
    ds = (DESIGN / "mooduo.css").read_text(encoding="utf-8")
    app = (WEB / "static" / "mooduo.css").read_text(encoding="utf-8")
    assert "tabular-nums" in ds and ".mo-money" in ds and 'input[type="number"]' in ds
    assert '"tnum" 0' not in ds          # não desligar tnum globalmente
    assert ".num { font-variant-numeric: tabular-nums" in app
