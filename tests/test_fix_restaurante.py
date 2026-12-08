"""Correções da auditoria (SM-47) no Restaurante: tempo em horas e minutos e textos sem "(s)"."""

from __future__ import annotations

from pathlib import Path

TPL = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def test_duracao_legivel():
    from mooduo.web.app import duracao

    assert duracao(0) == "0 min" and duracao(45) == "45 min"
    assert duracao(60) == "1 h" and duracao(1513) == "25 h 13 min"        # o caixa mostrava "aberta há 1513 min"
    assert duracao(None) == "0 min" and duracao("x") == "" and duracao(-5) == "0 min"


def test_telas_do_restaurante_sem_plural_com_parenteses():
    for nome in ("restaurante_caixa.html", "restaurante_gerente.html", "restaurante_ifood.html",
                 "restaurante_mapa.html", "restaurante_painel.html"):
        txt = (TPL / nome).read_text("utf-8")
        assert "(s)" not in txt and "(ns)" not in txt, nome
    assert "duracao(f.minutos)" in (TPL / "restaurante_caixa.html").read_text("utf-8")
    assert "duracao(c.minutos)" in (TPL / "restaurante_painel.html").read_text("utf-8")
    assert "duracao(m.chamado_min)" in (TPL / "restaurante_mapa.html").read_text("utf-8")


def test_plural_e_duracao_renderizam():
    from mooduo.web.app import templates

    t = templates.env.from_string("{{ plural(n, 'comanda aberta', 'comandas abertas') }} · {{ duracao(m) }}")
    assert t.render(n=1, m=759) == "1 comanda aberta · 12 h 39 min"
    assert t.render(n=2, m=5) == "2 comandas abertas · 5 min"


def test_terminal_e_delivery():
    js = (TPL.parent / "static" / "restaurante_terminal.js").read_text("utf-8")
    assert "pedido(s)" not in js and '" pedidos do cliente"' in js
    css = (TPL.parent / "static" / "restaurante.css").read_text("utf-8")
    assert ".ifood-lista > .o-nocontent { grid-column: 1 / -1; }" in css    # vazio não fica espremido numa coluna
    assert "Nenhum pedido de delivery ainda." in (TPL / "restaurante_ifood.html").read_text("utf-8")
