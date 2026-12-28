"""Ensaio do checkout InfinitePay da vitrine sem conectar ao provedor."""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import configuracao as C, online as O, servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from mooduo.config import settings


class Provedor:
    pedidos = []
    consulta = {"success":True,"paid":True,"amount":2590,"paid_amount":2590,"installments":1,"capture_method":"pix"}

    def __init__(self,*_a,**kw):
        assert kw["chave_api"] == "SIMULADA"

    def _post(self,endpoint,body):
        assert endpoint == "/links"
        assert "customer" not in body
        self.pedidos.append(body)
        return {"url":"https://checkout.infinitepay.io/loja/pedido-ficticio"}

    def consultar(self,handle,referencia,nsu,slug):
        assert handle=="loja-teste" and referencia==self.pedidos[-1]["order_nsu"] and slug=="checkout-ficticio"
        return self.consulta


@pytest.mark.parametrize("com_promocao", [False, True])
def test_pedido_loja_link_pagamento_confirmado_e_repeticao(make_env,request,monkeypatch,com_promocao):
    from mooduo.web.app import app

    monkeypatch.setattr(settings,"scheduler_interval_seconds",30)
    monkeypatch.setattr(O,"Cliente",Provedor)
    monkeypatch.setattr(O.credenciais,"chave_da_empresa",lambda *_a:"SIMULADA")
    Provedor.pedidos.clear()
    cfg = uuid.uuid4()
    dados = {}
    criado = False

    def limpar():
        with make_env("A",rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND email='online@example.invalid'",(env.company_id,))
            env.conn.execute("DELETE FROM ecommerce_cliente WHERE company_id=%s AND email='online@example.invalid'",(env.company_id,))
            env.conn.execute("DELETE FROM ecommerce_infinitepay_config WHERE company_id=%s",(env.company_id,))
            env.conn.execute("DELETE FROM infinitepay_config WHERE id=%s",(cfg,))
            if dados.get("diario"):
                env.conn.execute("DELETE FROM fin_diario WHERE id=%s",(dados["diario"],))
            if dados.get("entrega"):
                env.conn.execute("DELETE FROM ecommerce_metodo_entrega WHERE id=%s",(dados["entrega"],))
            if criado:
                remover_site(env)

    request.addfinalizer(limpar)
    with make_env("A",rollback=False) as env:
        cid = env.company_id
        diario = env["fin.diario"].create({"nome":"Diário de checkout de teste","codigo":"CWEB","tipo":"banco"})
        dados["diario"] = diario.id
        site = site_da_empresa(env)
        if not site:
            site = criar_site(env)
            criado = True
        publicar_site(env)
        lista = f"/s/{site.subdominio}{S.LOJA}"
        produto = env["core.produto"].create({"company_id":cid,"sku":uuid.uuid4().hex,
                                              "nome":"Produto Checkout Online","preco_base":28.78 if com_promocao else 25.90})
        if com_promocao:
            from mooduo import clock
            from datetime import timedelta
            agora = clock.now()
            promo = env["catalogo.promocao"].create({"nome":"Checkout promoção", "inicio":agora-timedelta(minutes=1),
                "fim":agora+timedelta(days=1), "tipo":"percentual", "valor":10})
            env["catalogo.promocao_regra"].create({"promocao_id":promo.id,"produto_id":produto.id})
            promo.transicionar("liberada")
        S.publicar_produto(env,site,produto.id,ativo=True,categoria=None,descricao="")
        dados["entrega"] = C.salvar_configuracao(env,"entregas",{"tipo":"retirada","nome":"Retirada Online Teste",
                                                                 "valor":"0","ativo":"1"})
        env.conn.execute("""INSERT INTO infinitepay_config (id,company_id,nome,handle,segredo_ref,diario_id,url_publica)
            VALUES (%s,%s,'Checkout teste','loja-teste','MOODUO_INFINITEPAY_TEST',%s,'https://app.example.com')""",
            (cfg,cid,diario.id))
        assert O.opcoes(env,25.90)==[]
        O.configurar(env,ativo=True,pix=True,baixar=True)

    visitante = TestClient(app)
    ficha = visitante.get(f"{lista}/produto/{produto.id}")
    assert ficha.status_code == 200
    t = re.search(r'name="loja_token" value="([^"]+)"',ficha.text).group(1)
    rota = lista + "/acao"
    resp = visitante.post(rota,data={"loja_token":t,"acao":"adicionar","produto":str(produto.id),"quantidade":"1"})
    assert "Entre para finalizar" in resp.text
    from tests.test_ecommerce_site import _criar_conta, _token

    resp = _criar_conta(visitante, lista, "online@example.invalid", "Cliente de teste")
    t = _token(resp)
    assert O.ROTULO in resp.text
    checkout = {"loja_token":t,"acao":"fechar","entrega":str(dados["entrega"]),"pagamento":str(O.OPCAO),
                "nome":"Cliente de teste","email":"online@example.invalid","subtotal":"25.90",
                f'frete_{dados["entrega"]}':"0.00"}
    assert "preparando" in visitante.post(rota,data=checkout).text
    assert O.gerar_um(cid) and not O.gerar_um(cid)
    assert len(Provedor.pedidos)==1
    pedido = Provedor.pedidos[0]
    assert pedido["items"][0]["price"] == 2590 and pedido["options"]["single_payment"]
    assert {"pix","credit_card"}==set(pedido["options"]["payment_methods_enabled"])
    recebido = lista + "/pedido-recebido"
    assert "checkout.infinitepay.io/loja/pedido-ficticio" in visitante.get(recebido).text
    assert "checkout.infinitepay.io/loja/pedido-ficticio" not in TestClient(app).get(recebido).text

    rota_aviso = pedido["webhook_url"].split("app.example.com",1)[1]
    aviso = {"order_nsu":pedido["order_nsu"],"transaction_nsu":"nsu-ecommerce-teste",
             "invoice_slug":"checkout-ficticio","amount":1,"paid_amount":1}
    assert visitante.post(rota_aviso[:-1]+"z",json=aviso).status_code==404
    assert visitante.post(rota_aviso,json={**aviso,"order_nsu":str(uuid.uuid4())}).status_code==404
    assert visitante.post(rota_aviso,json=aviso).status_code==200
    assert visitante.post(rota_aviso,json=aviso).status_code==200
    assert "Pagamento confirmado" not in visitante.get(recebido).text
    with make_env("A",rollback=False) as env:
        assert O.confirmar_um(env) and not O.confirmar_um(env)
        row = env.conn.execute("""SELECT p.estado,c.centavos,c.pago_centavos,c.financeiro
           FROM ecommerce_pedido p JOIN ecommerce_infinitepay_checkout c ON c.pedido_id=p.id AND c.company_id=p.company_id
           WHERE p.company_id=%s AND p.email='online@example.invalid'""",(cid,)).fetchone()
        assert row == ("pago",2590,2590,"pendente")
        uso = env.conn.execute("SELECT u.estado,u.liquido FROM catalogo_promocao_uso u JOIN ecommerce_pedido p "
            "ON p.company_id=u.company_id AND p.id::text=u.referencia WHERE p.email='online@example.invalid' "
            "AND p.company_id=%s AND u.canal='ecommerce'", (cid,)).fetchone()
        if com_promocao:
            assert uso == ("confirmado", __import__("decimal").Decimal("25.90"))
        else:
            assert uso is None
        assert O.tentar_baixa(env) is None  # nenhum título a receber foi criado automaticamente
    assert "Pagamento confirmado" in visitante.get(recebido).text


@pytest.mark.parametrize("url",[
    "https://app.infinitepay.io/external-checkout","https://checkout.infinitepay.io.site.example/pagar",
    "http://checkout.infinitepay.io/pagar","https://alguem@checkout.infinitepay.io/pagar",
    "https://checkout.infinitepay.io:8443/pagar",
])
def test_endereco_checkout_rejeita_outros_destinos(url):
    assert O.checkout_url(url) is None
