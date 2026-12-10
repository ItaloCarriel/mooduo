"""Cotação com respostas sintéticas; nenhum pedido é enviado a transportadora."""
import json
import time
from decimal import Decimal

import httpx
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import configuracao as C, frete as F, pagamentos as P, servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from tests.test_ecommerce_site import _produto, _token

ORIGEM = dict(cep="76801-000", logradouro="Rua Um", numero="10", bairro="Centro", cidade="Porto Velho", uf="RO")
DESTINO = {**ORIGEM, "logradouro": "Rua Dois", "numero": "22"}
PROVEDOR = {"ativo": True, "client_id": "teste", "client_secret": "segredo-sintetico", "customer_id": "fake-uber"}


def _configurar(monkeypatch, empresa):
    monkeypatch.setenv("MOODUO_ECOMMERCE_FRETE_JSON", json.dumps({
        str(empresa): {"origem": ORIGEM, "99": PROVEDOR, "uber": PROVEDOR}
    }))


def _transport(agora, *, moeda_uber="brl"):
    def enviar(request):
        if request.url.path.endswith("/token"):
            if request.url.host == "auth.uber.com":
                assert "scope=eats.deliveries" in request.content.decode()
                return httpx.Response(200, json={"access_token": "uber-fake"})
            assert request.url.host == "entrega-api.99app.com"
            assert json.loads(request.content)["scope"] == "entrega.order"
            return httpx.Response(200, json={"errno": 0, "data": {"access_token": "99-fake"}})
        if request.url.path == "/entrega/v1/order/estimate":
            assert request.headers["Authorization"] == "Bearer 99-fake"
            payload = json.loads(request.content)
            assert payload["dropoff_info"]["structured_address"]["street"] == "Rua Dois"
            assert payload["dropoff_info"]["structured_address"]["CEP"] == "76801-000"
            assert payload["pickup_info"]["structured_address"]["country"] == "BRASIL"
            return httpx.Response(200, json={"errno": 0, "data": {
                "id": "c99", "fee": 1330, "currency": "R$", "expires_time": agora + 300}})
        assert request.url.path == "/v1/customers/fake-uber/delivery_quotes"
        assert request.headers["Authorization"] == "Bearer uber-fake"
        payload = json.loads(request.content)
        assert json.loads(payload["dropoff_address"])["country"] == "BR"
        return httpx.Response(200, json={"id": "cuber", "fee": 1765, "currency": moeda_uber,
                                          "expires": str(agora + 420), "duration": 25})
    return httpx.MockTransport(enviar)


def test_frete_vincula_tenant_site_endereco_e_carrinho(monkeypatch):
    _configurar(monkeypatch, "emp")
    agora = int(time.time())
    endereco = F.Endereco.ler(DESTINO)
    sessao = {"token": "x", "chave": "a"}
    with httpx.Client(transport=_transport(agora)) as c:
        sessao["fretes"] = F.cotar("emp", "site", sessao, {"sku": 2}, endereco, agora=agora, cliente=c)
    listar = F.opcoes
    resultado = listar("emp", "site", sessao, {"sku": 2}, endereco, agora=agora)
    assert [(x["nome"], x["valor"]) for x in resultado] == [
        ("99 Entrega", Decimal("13.30")), ("Uber Direct", Decimal("17.65"))]
    assert listar("emp2", "site", sessao, {"sku": 2}, endereco, agora=agora) == []
    assert listar("emp", "site2", sessao, {"sku": 2}, endereco, agora=agora) == []
    assert listar("emp", "site", {**sessao, "token": "outro"}, {"sku": 2}, endereco, agora=agora) == []
    assert listar("emp", "site", sessao, {"sku": 1}, endereco, agora=agora) == []
    assert listar("emp", "site", sessao, {"sku": 2}, F.Endereco.ler(ORIGEM), agora=agora) == []
    assert listar("emp", "site", sessao, {"sku": 2}, endereco, agora=agora+420) == []
    with httpx.Client(transport=_transport(agora, moeda_uber="USD")) as c:
        invalido = F.cotar("emp", "site", sessao, {"sku": 2}, endereco, agora=agora, cliente=c)
    assert set(invalido) == {"99"}


def test_checkout_guarda_frete_autoritativo_e_rejeita_valor_adulterado(make_env, request, monkeypatch):
    from mooduo.web import app

    criado = False
    email = "checkout-frete@example.invalid"

    def limpar():
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND email=%s", (env.company_id, email))
            env.conn.execute("DELETE FROM ecommerce_forma_pagamento WHERE company_id=%s AND id=%s", (env.company_id, pg))
            env.conn.execute("DELETE FROM ecommerce_publicacao WHERE company_id=%s AND produto_id=%s", (env.company_id, produto))
            if criado:
                remover_site(env)

    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        if not site:
            site = criar_site(env)
            criado = True
        publicar_site(env)
        empresa = env.company_id
        loja = f"/s/{site.subdominio}{S.LOJA}"
        produto = _produto(env, "Produto frete cotado", 40).id
        S.publicar_produto(env, site, produto, ativo=True, categoria=None, descricao="")
        pg = C.salvar_configuracao(env, "pagamentos", {"nome": "Teste cotação", "ativo": "1"})
    request.addfinalizer(limpar)
    _configurar(monkeypatch, empresa)
    agora = int(time.time())
    cotar = F.cotar

    def simular(*args):
        with httpx.Client(transport=_transport(agora)) as c:
            return cotar(*args, agora=agora, cliente=c)

    monkeypatch.setattr(F, "cotar", simular)
    enviados = []
    reservar = P.reservar

    def registrar(env, pedido, total, pagamento):
        enviados.append(total)
        return reservar(env, pedido, total, pagamento)

    monkeypatch.setattr(P, "reservar", registrar)
    browser = TestClient(app.app)
    token = _token(browser.get(loja + "/produto/" + str(produto)))
    rota = loja + "/acao"
    assert browser.post(rota, data={"acao": "adicionar", "produto": str(produto), "quantidade": "1",
                                     "loja_token": token}).status_code == 200
    from tests.test_ecommerce_site import _criar_conta

    token = _token(_criar_conta(browser, loja, email))
    resposta = browser.post(rota, data={"acao": "cotar_frete", "loja_token": token, **DESTINO})
    assert resposta.status_code == 200
    assert "99 Entrega" in resposta.text and "R$ 53,30" in resposta.text
    assert "Uber Direct" in resposta.text and "R$ 57,65" in resposta.text
    eid = F.IDS["99"]
    destino = F.Endereco.ler(DESTINO)
    finalizar = {"acao": "fechar", "loja_token": token, "entrega": str(eid), "pagamento": str(pg),
                "nome": "Pessoa Teste", "email": email, "subtotal": "40", "endereco": destino.texto(),
                **DESTINO, f"frete_{eid}": "13.30"}
    assert browser.post(rota, data={**finalizar, f"frete_{eid}": "0"}).status_code == 422
    assert browser.post(rota, data={**finalizar, "logradouro": "Outro"}).status_code == 422
    assert browser.post(rota, data=finalizar).status_code == 200
    assert enviados == [Decimal("53.30")]
    with make_env("A") as env:
        assert env.conn.execute("""SELECT subtotal,frete,frete_provedor,frete_referencia
            FROM ecommerce_pedido WHERE company_id=%s AND email=%s""",
            (empresa, email)).fetchone() == (Decimal("40"), Decimal("13.30"), "99", "c99")


def test_expiracao_timestamp_99_e_iso_uber():
    assert F._timestamp("1893456000") == 1893456000
    assert F._timestamp(1893456000) == 1893456000
    assert F._timestamp("1893456000000") == 1893456000
    assert F._timestamp("2030-01-01T00:00:00.000Z") == 1893456000
