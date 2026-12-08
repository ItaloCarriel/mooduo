"""Correções da auditoria (SM-47) no PDV: valores em reais nas mensagens, plurais e fundo de troco legível."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mooduo"


def test_reais_nas_mensagens_do_caixa():
    from decimal import Decimal as D

    from mooduo.addons.mooduo_pos_base.caixa import _reais as r1
    from mooduo.addons.mooduo_pos_retail.servico import _reais as r2

    for f in (r1, r2):
        assert f(D("50.00")) == "R$ 50,00" and f(D("1234.5")) == "R$ 1.234,50" and f(0) == "R$ 0,00"


def test_mensagens_de_pagamento_usam_virgula():
    fonte = (ROOT / "addons" / "mooduo_pos_retail" / "servico.py").read_text("utf-8")
    assert 'f"Faltam {_reais(diferenca)} para fechar a venda."' in fonte
    assert "R$ {diferenca}" not in fonte and "R$ {-diferenca}" not in fonte


def test_toasts_do_pdv_sem_ponto_decimal():
    for nome in ("pdv_web.py", "caixa_controle_web.py"):
        txt = (ROOT / "web" / nome).read_text("utf-8")
        assert "R$ {valor}" not in txt and "R$ {diferenca}" not in txt and "R$ {dif}" not in txt, nome
        assert "R$ {r.valor}" not in txt and "R$ {r['total']}" not in txt, nome
        assert "_brl(" in txt, nome


def test_lista_de_caixas_plural_e_fundo_em_reais():
    html = (ROOT / "web" / "templates" / "pdv.html").read_text("utf-8")
    assert "caixa(s)" not in html and "plural(caixas|length, 'caixa', 'caixas')" in html
    assert "fundo {{ c.fundo|brl }}" in html and "fundo R$ {{" not in html
    js = (ROOT / "web" / "static" / "pdv_offline.js").read_text("utf-8")
    assert "venda(s)" not in js and "pendente(s)" not in js and "enviada(s)" not in js
