"""Correções da auditoria (SM-47) na Loja de roupas/moda: plurais, CPF/CNPJ legível e saldo negativo destacado."""

from __future__ import annotations

from pathlib import Path

TPL = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def test_documento_do_cliente_legivel():
    from mooduo.web.loja_web import _doc

    assert _doc("52998224725") == "529.982.247-25"
    assert _doc("12345678000195") == "12.345.678/0001-95"
    assert _doc("00000000000") == "" and _doc(None) == "" and _doc("") == ""          # consumidor final: traço na tela


def test_telas_da_loja_sem_plural_com_parenteses():
    for nome in ("loja_estoque.html", "loja_relatorios.html", "loja_cliente_compras.html", "loja_clientes.html"):
        txt = (TPL / nome).read_text("utf-8")
        assert "(ões)" not in txt and "(s)" not in txt, nome
    web = (TPL.parent / "loja_web.py").read_text("utf-8")
    assert "variação(ões)" not in web and "já existia(m)" not in web


def test_plurais_renderizam():
    from mooduo.web.app import templates

    t = templates.env.from_string("{{ plural(n, 'variação está', 'variações estão') }} no mínimo")
    assert t.render(n=1) == "1 variação está no mínimo" and t.render(n=6) == "6 variações estão no mínimo"


def test_estoque_destaca_saldo_negativo():
    html = (TPL / "loja_estoque.html").read_text("utf-8")
    assert "i.negativo" in html and "Saldo negativo" in html and "o-badge-err" in html
    web = (TPL.parent / "loja_web.py").read_text("utf-8")
    assert '"negativo": (row.get("saldo") or 0) < 0' in web
