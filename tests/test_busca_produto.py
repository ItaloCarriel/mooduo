"""Busca de produto (adicionar linha e campo de produto): unidade, código de barras, preço de venda e estoque."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

COLUNAS = ["Produto", "Un.", "Cód. barras", "Preço de venda", "Disponível"]


def test_busca_de_produto_mostra_unidade_codigo_de_barras_preco_e_estoque(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas, por causa da importação circular)
    from mooduo.web.records import buscar_relacao, extras_busca_produto

    with make_env("A") as env:
        from mooduo.addons.mooduo_catalogo.models import registrar_estoque

        p1 = env["core.produto"].create({"sku": "BUSCA-1", "nome": "Produto da busca", "gtin": "7891234567895",
                                         "uom": "un", "preco_base": D("12.50")})
        registrar_estoque(env, {p1.id: D("7.5")})                       # o estoque só muda por importação ou movimento
        d = buscar_relacao(env, "core.produto", q="BUSCA-1")
        assert d["colunas"] == COLUNAS and d["total"] == 1
        assert d["itens"][0]["extra"] == ["UN", "7891234567895", "R$ 12,50", "7,5"]
        assert buscar_relacao(env, "core.produto", q="7891234567895")["total"] == 1          # acha pelo código de barras

        env["core.produto"].create({"sku": "BUSCA-2", "nome": "Sem estoque informado", "uom": "kg", "preco_base": D("3")})
        sem = buscar_relacao(env, "core.produto", q="BUSCA-2")["itens"][0]["extra"]
        assert sem == ["KG", "", "R$ 3,00", "—"]                                              # estoque não controlado

        hoje = dt.date.today()
        promo = {"preco_base": D("20"), "em_promocao": True, "preco_promocao": D("15.90"),
                 "promocao_inicio": hoje - dt.timedelta(days=1), "promocao_fim": hoje + dt.timedelta(days=1), "uom": "un"}
        assert extras_busca_produto(promo)[2] == "R$ 15,90"                                   # promoção valendo
        assert extras_busca_produto({**promo, "promocao_fim": hoje - dt.timedelta(days=1)})[2] == "R$ 20,00"   # já acabou
        assert extras_busca_produto({"preco_base": D("1000"), "estoque_atual": D("1234.5")})[3] == "1.234,5"
