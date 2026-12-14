"""L1b: telas em tempo real fecham pelo padrão (X de ícone com data-dialog-close; sem × / ✕ em texto)."""
from pathlib import Path

T = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"
J = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static"
TELAS = ["restaurante_salao_fechar.html", "restaurante_mapa.html", "pdv_caixa.html", "pdv_caixa_painel.html"]


def test_x_de_fechar_sem_caractere_em_texto():
    for nome in TELAS:
        txt = (T / nome).read_text(encoding="utf-8")
        assert "&times;" not in txt, f"{nome}: X de fechar em texto (&times;)"
        assert "✕" not in txt, f"{nome}: X de fechar em texto (✕)"


def test_x_do_dialogo_usa_o_atributo_padrao():
    txt = (T / "restaurante_salao_fechar.html").read_text(encoding="utf-8")
    assert txt.count('class="o-btn-icon salao-x" data-dialog-close aria-label="Fechar"') == 2
    assert "data-modal-fechar" not in txt


def test_scripts_de_tempo_real_aceitam_o_atributo_padrao():
    assert "[data-dialog-close]" in (J / "restaurante_mapa.js").read_text(encoding="utf-8")
    assert "[data-dialog-close]" in (J / "restaurante_cliente.js").read_text(encoding="utf-8")
    for nome in ("pdv.html", "pdv_caixa.html", "pdv_cupom.html"):
        assert "[data-dialog-close]" in (T / nome).read_text(encoding="utf-8"), nome


def test_botao_de_remover_item_e_icone_de_toque():
    txt = (T / "pdv_caixa_painel.html").read_text(encoding="utf-8")
    assert 'class="o-btn-icon pc-remover"' in txt
    css = (J / "pdv_caixa.css").read_text(encoding="utf-8")
    assert ".o-btn-icon.pc-remover { width: 44px; height: 44px;" in css
