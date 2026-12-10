"""Ficha padrão de Produtos: a visibilidade e a gravação seguem os módulos da empresa."""
import uuid
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_core import segmentos
from mooduo.web import visibilidade_produto as vis


def _campos(raiz):
    return {campo.get("name") for campo in raiz.iter("field")}


def test_ficha_condiciona_apenas_campos_de_modulos_e_preserva_xml_tecnico(conn, monkeypatch):
    raiz, *_ = V.resolve(conn, "core.produto", "form")
    assert {"mao_de_obra", "controla_lote", "preco_caixa", "situacao_abc", "farmaco"} <= _campos(raiz)
    monkeypatch.setattr(vis, "instalados", lambda _conn: {"mooduo_catalogo", "mooduo_fiscal_br",
                                                        "mooduo_service", "mooduo_petshop", "mooduo_loja_roupas"})
    monkeypatch.setattr(segmentos, "desligados", lambda _conn, _cid: {"mooduo_petshop", "mooduo_loja_roupas"})
    vis.adequar(SimpleNamespace(conn=conn, company_id=uuid.uuid4()), raiz)
    assert {"nome", "sku", "preco_base", "ncm_id", "mao_de_obra", "nao_desconta_ordem_servico"} <= _campos(raiz)
    assert not (_campos(raiz) & {"estoque_atual", "qtd_comprada", "controla_lote", "preco_caixa",
                                 "especies_pagamento_ids", "situacao_abc", "farmaco"})
    assert raiz.find(".//page[@name='estoque']") is None
    assert raiz.find(".//group[@name='op_venda']") is None


def test_produto_na_ficha_ignora_post_de_opcao_oculta_sem_apagar_valor(make_env, monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    com = {}
    with make_env("A", rollback=False) as env:
        p = env["core.produto"].create({"nome": "Ficha recortada teste", "sku": "TEST-" + uuid.uuid4().hex[:12],
                                      "preco_base": Decimal("25"), "preco_caixa": Decimal("22"),
                                      "nao_desconta_ordem_servico": True})
        com.update(pid=p.id, cid=env.company_id, sku=p.sku)
    real = segmentos.desligados

    def apenas_esta_empresa(conn, company_id):
        return real(conn, company_id) | ({"mooduo_service", "mooduo_petshop"} if company_id == com["cid"] else set())

    monkeypatch.setattr(segmentos, "desligados", apenas_esta_empresa)
    try:
        rota = f"/produtos/{com['pid']}"
        c = TestClient(W.app)
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        c.post("/empresa", data={"company_id": str(com["cid"]), "next": rota})
        r = c.get(rota)
        assert r.status_code == 200 and "Ficha recortada teste" in r.text
        assert 'name="preco_caixa"' not in r.text and 'name="nao_desconta_ordem_servico"' not in r.text
        resp = c.post(rota, data={"nome": "Nome atualizado teste", "sku": com["sku"], "preco_caixa": "99.90",
                                 "nao_desconta_ordem_servico": "0"}, follow_redirects=False)
        assert resp.status_code == 303
        with make_env("A") as env:
            p = env["core.produto"].browse([com["pid"]])
            assert p.nome == "Nome atualizado teste"
            assert p.preco_caixa == Decimal("22.00") and p.nao_desconta_ordem_servico
    finally:
        with make_env("A", rollback=False) as env:
            env["core.produto"].browse([com["pid"]]).unlink()
