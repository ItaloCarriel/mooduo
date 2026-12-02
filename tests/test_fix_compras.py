"""Correções da auditoria (SM-47) em Compras: 404 amigável, textos de Compras (não de Vendas) e quantidades legíveis."""

from __future__ import annotations

import pathlib
from types import SimpleNamespace

from fastapi.testclient import TestClient

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _login(c):
    from mooduo.seed import ADMIN_PASSWORD

    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200


def test_id_invalido_no_endereco_da_tela_abre_404_e_a_api_segue_422():
    from mooduo.web.app import app

    with TestClient(app) as c:
        _login(c)
        for u in ("/compras/xyz/pdf", "/compras/xyz/devolucao", "/devolucao-compra/nova/xyz"):
            r = c.get(u)
            assert r.status_code == 404 and "text/html" in r.headers["content-type"], u
        r = c.get("/compras/xyz/pdf", headers={"accept": "application/json"})
        assert r.status_code == 422                                   # quem pede JSON continua com o detalhe técnico
        assert c.get("/fiscal/nao-e-uuid").status_code == 422         # fora de Compras nada muda


def test_botao_do_pedido_de_compra_diz_recebimento():
    xml = (RAIZ / "mooduo/addons/mooduo_fatura/views/fatura_views.xml").read_text("utf-8")
    assert 'string="Recebimento" icon="box" href="/compras/{id}/carrinho"' in xml
    assert 'string="Carrinho" icon="box" href="/vendas/{id}/carrinho"' in xml


def test_recebimento_e_entrega_cada_um_com_o_seu_nome():
    from mooduo.web.fatura_web import botoes_carrinho

    def textos(tipo):
        b = botoes_carrinho(SimpleNamespace(id="1", estado="pendente", tipo=tipo, venda_id=None, compra_id=None))
        return " ".join(f"{x.get('label')} {x.get('confirm')} {x.get('confirm_title')}" for x in b)

    assert "carrinho" not in textos("recebimento").lower() and "Concluir o recebimento?" in textos("recebimento")
    assert "carrinho" not in textos("entrega").lower() and "Cancelar a entrega?" in textos("entrega")


def test_devolucao_de_compra_nao_sugere_cliente_desistiu_e_usa_virgula():
    t = (RAIZ / "mooduo/web/templates/devolucao_form.html").read_text("utf-8")
    assert "{% if cfg.app == 'vendas' %}Ex.: produto com defeito, item errado, cliente desistiu{% else %}" in t
    assert "replace('.', ',')" in t and "'%g'|format(i.faturado|float))|replace" in t


def test_mensagem_de_devolucao_com_quantidade_limpa():
    from decimal import Decimal as D

    from mooduo.addons.mooduo_fatura import devolucao as DV

    assert DV._txt(D("1.0000")) == "1" and DV._txt(D("2.5000")) == "2,5" and DV._txt(D("0")) == "0"
