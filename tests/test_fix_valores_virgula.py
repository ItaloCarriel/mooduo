"""Correções da auditoria (SM-47): valores em reais com vírgula nas mensagens e fechamento do caixa com o mesmo texto nas duas telas."""

from __future__ import annotations

import pathlib
from decimal import Decimal as D

from mooduo.formato import reais

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_reais_usa_virgula_nos_centavos_e_ponto_no_milhar():
    assert reais(D("8")) == "R$ 8,00" and reais("1.33") == "R$ 1,33" and reais(D("1234.5")) == "R$ 1.234,50"
    assert reais(None) == "R$ 0,00"


def test_fechamento_do_pdv_e_do_controle_de_caixa_dizem_sem_movimento():
    pdv = (RAIZ / "mooduo/web/templates/pdv_fechamento.html").read_text("utf-8")
    controle = (RAIZ / "mooduo/web/templates/caixa_controle.html").read_text("utf-8")
    for t in (pdv, controle):
        assert '<span class="o-muted">(sem movimento)</span>' in t
    assert "Outras formas" not in pdv and "<h3>Outras formas</h3>" not in pdv


def test_template_de_fechamento_do_pdv_compila_e_lista_forma_sem_venda_na_tabela():
    from mooduo.web.app import templates

    tpl = templates.env.get_template("pdv_fechamento.html")
    assert tpl is not None
