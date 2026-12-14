"""Padronização L3c: telas do PDV, controle de caixa, cupom, balança e páginas avulsas sem estilo embutido."""
from pathlib import Path
import re

WEB = Path(__file__).resolve().parents[1] / "mooduo" / "web"
T = WEB / "templates"
S = WEB / "static"

SEM_STYLE = ["pdv_terminais.html", "_pdv_terminal.html", "caixa_controle.html", "pdv_cupom.html",
             "balanca_etiquetas.html", "petshop_assinar.html", "restaurante_conferencia.html"]


def test_templates_sem_style_inline_nem_bloco():
    for nome in SEM_STYLE:
        txt = (T / nome).read_text(encoding="utf-8")
        assert "style=" not in txt, nome
        assert "<style" not in txt, nome


def test_folhas_ligadas_nas_telas():
    pares = {
        "pdv_terminais.html": ["pdv_telas.css"],
        "caixa_controle.html": ["pdv_telas.css"],
        "pdv_cupom.html": ["pdv_telas.css", "pdv_cupom.css"],
        "balanca_etiquetas.html": ["pdv_telas.css", "balanca.css"],
        "petshop_assinar.html": ["petshop_assinar.css"],
        "restaurante_conferencia.html": ["restaurante_conferencia.css"],
    }
    for nome, folhas in pares.items():
        txt = (T / nome).read_text(encoding="utf-8")
        for f in folhas:
            assert f"/static/{f}" in txt, (nome, f)
            assert (S / f).exists(), f


def test_cantos_seguem_o_padrao():
    for f in ["pdv_telas.css", "pdv_cupom.css", "balanca.css", "petshop_assinar.css", "restaurante_conferencia.css"]:
        css = (S / f).read_text(encoding="utf-8")
        for valor in re.findall(r"border-radius:\s*([^;]+);", css):
            assert valor.strip().startswith("var(--radius") or valor.strip() in ("0", "50%"), (f, valor)


def test_conferencia_sem_important_na_barra():
    css = (S / "restaurante_conferencia.css").read_text(encoding="utf-8")
    assert "body .barra { display: none; }" in css
