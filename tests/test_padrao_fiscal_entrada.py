"""L3a: Fiscal e Entrada sem <style>/style= no template; o CSS da tela fica em static/fiscal.css."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] / "mooduo" / "web"
TELAS = ["fiscal_preparar.html", "fiscal_form.html", "entrada_nota.html", "entrada_item.html", "devolucao_form.html", "_dfe_parts.html"]


def test_telas_do_fiscal_sem_estilo_inline_e_com_o_css_da_tela():
    for nome in TELAS:
        txt = (RAIZ / "templates" / nome).read_text(encoding="utf-8")
        assert "<style" not in txt and "style=" not in txt, nome
        assert "/static/fiscal.css" in txt, nome


def test_dialogo_do_item_fecha_pelo_atributo_padrao():
    txt = (RAIZ / "templates" / "fiscal_preparar.html").read_text(encoding="utf-8")
    assert "data-fechar-item" not in txt
    assert 'class="o-modal o-item-modal fiscal-item-dlg"' in txt
    assert "o-item-modal [data-dialog-close]" in txt


def test_css_do_fiscal_sem_canto_fora_do_padrao():
    css = (RAIZ / "static" / "fiscal.css").read_text(encoding="utf-8")
    assert ".o-item-abas button.active" in css and "width: min(900px, 94vw)" in css
    assert not re.search(r"border-radius:\s*[0-9]+px", css)
