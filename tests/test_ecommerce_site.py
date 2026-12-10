"""Loja publica: a empresa vem do site, nao do navegador."""

from __future__ import annotations

import re
import uuid
from io import BytesIO
from decimal import Decimal

from fastapi.testclient import TestClient
from PIL import Image

from mooduo.addons.mooduo_ecommerce import configuracao as C, servico as S
from mooduo.addons.mooduo_website.midia import guardar
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa


def _token(resp):
    return re.search(r'name="loja_token" value="([^"]+)"', resp.text).group(1)


def _criar_conta(browser, loja, email, nome="Comprador teste"):
    pagina = browser.get(loja + "/conta")
    assert pagina.status_code == 200 and "Criar conta" in pagina.text
    senha = "teste-sintetico-1234"
    resp = browser.post(loja + "/acao", data={"acao": "cadastrar", "loja_token": _token(pagina),
        "nome": nome, "email": email, "senha": senha, "confirmacao": senha})
    assert resp.status_code == 200 and "Conta da loja" in resp.text, resp.text[-4000:]
    return resp


def _produto(env, nome, preco=10):
    return env["core.produto"].create({"company_id":env.company_id,"sku":uuid.uuid4().hex,"nome":nome,"preco_base":preco})


def test_checkout_http_sem_cobranca_e_isolamento(make_env, conn, request, tmp_path, monkeypatch):
    from mooduo.web import app as A

    monkeypatch.setenv("MOODUO_SITE_MEDIA_DIR",str(tmp_path))

    def limpar():
        with make_env("A",rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND email='teste@example.invalid'", (env.company_id,))
            env.conn.execute("DELETE FROM ecommerce_cliente WHERE company_id=%s AND email='teste@example.invalid'", (env.company_id,))
            env.conn.execute("DELETE FROM ecommerce_metodo_entrega WHERE company_id=%s AND nome='Retirada teste'", (env.company_id,))
            env.conn.execute("DELETE FROM ecommerce_forma_pagamento WHERE company_id=%s AND nome='Pagamento na retirada teste'", (env.company_id,))
        for sigla in criados:
            with make_env(sigla,rollback=False) as env:
                remover_site(env)

    criados = []
    request.addfinalizer(limpar)
    with make_env("A", rollback=False) as env:
        site_a = site_da_empresa(env)
        if not site_a:
            site_a = criar_site(env)
            criados.append("A")
        publicar_site(env)
        portal = f"/s/{site_a.subdominio}"
        loja = portal + S.LOJA
        publicado = _produto(env,"Caneca da loja A",20).id
        oculto = _produto(env,"Oculto na loja A",25).id
        arquivo = BytesIO()
        Image.new("RGB",(32,32),"white").save(arquivo,format="PNG")
        foto = guardar(env,site_a,"foto-teste.png",arquivo.getvalue())
        S.publicar_produto(env,site_a,publicado,ativo=True,categoria=None,descricao="Caneca de teste",imagem_id=foto.id)
        entrega = C.salvar_configuracao(env,"entregas",{"nome":"Retirada teste","tipo":"retirada","valor":"0","ativo":"1"})
        pagamento = C.salvar_configuracao(env,"pagamentos",{"nome":"Pagamento na retirada teste","ativo":"1"})
    with make_env("B",rollback=False) as env:
        site_b = site_da_empresa(env)
        if not site_b:
            site_b = criar_site(env)
            criados.append("B")
        publicar_site(env)
        loja_b = f"/s/{site_b.subdominio}{S.LOJA}"

    # Sem lifespan: o conftest já criou o ambiente de teste; a navegação passa pelo ASGI real.
    browser = TestClient(A.app)
    assert 'href="' + loja + '"' in browser.get(portal + "/").text
    resp = browser.get(loja)
    assert resp.status_code == 200 and "Caneca da loja A" in resp.text
    assert "Oculto na loja A" not in resp.text
    imagem = browser.get(f"{loja}/imagem/{publicado}")
    assert imagem.status_code==200 and imagem.headers["Content-Type"]=="image/jpeg"
    assert browser.get(f"{loja_b}/imagem/{publicado}").status_code==404
    assert browser.get(f"{loja}/imagem/{oculto}").status_code==404
    assert browser.get(f"{loja}/produto/{oculto}").status_code == 404
    assert browser.get(f"{loja_b}/produto/{publicado}").status_code == 404
    ficha = browser.get(f"{loja}/produto/{publicado}")
    t = _token(ficha)
    rota = loja + "/acao"
    form = {"acao":"adicionar","produto":str(publicado),"quantidade":"2"}
    assert browser.post(rota,data=form).status_code == 403
    assert browser.post(rota,data={**form,"loja_token":t},follow_redirects=False).status_code == 303
    resp = browser.get(loja + "/carrinho")
    assert "R$ 40,00" in resp.text and "no-store" in resp.headers["Cache-Control"], resp.text.split("<main>",1)[-1][:2400]
    checkout = {"acao":"fechar","loja_token":t,"entrega":str(entrega),"pagamento":str(pagamento),
                "nome":"Comprador teste loja","email":"teste@example.invalid","subtotal":"40.00",
                f"frete_{entrega}":"0.00"}
    bloqueado = browser.post(rota, data=checkout, follow_redirects=False)
    assert bloqueado.status_code == 303 and bloqueado.headers["Location"].endswith("/loja/conta")
    with make_env("A") as env:
        assert not env.conn.execute("SELECT 1 FROM ecommerce_pedido WHERE email='teste@example.invalid'").fetchone()
    autenticado = _criar_conta(browser, loja, "teste@example.invalid")
    assert "R$ 40,00" in autenticado.text
    checkout["loja_token"] = _token(autenticado)
    checkout["email"] = "ignorado@example.invalid"  # orçamento segue vinculado à conta autenticada
    assert browser.post(rota,data={**checkout,"subtotal":"0.01"}).status_code == 422
    result = browser.post(rota,data=checkout)
    assert result.status_code == 200 and "Nenhum pagamento foi feito" in result.text
    pedido = re.search(r"WEB-[0-9A-F]{12}",result.text).group()
    assert browser.post(rota,data=checkout).status_code == 403  # o token é rotacionado depois do pedido
    with make_env("A") as env:
        assert env.conn.execute("""SELECT p.email,c.email FROM ecommerce_pedido p
            JOIN ecommerce_cliente c ON (p.cliente_loja_id,p.site_id,p.company_id)=(c.id,c.site_id,c.company_id)
            WHERE p.numero=%s""", (pedido,)).fetchone() == ("teste@example.invalid",)*2
    with make_env("A",allowed="AB") as env:
        rows = S.pedidos(env,env["site.site"].browse([site_a.id]),q=pedido,nao_pagos=True)
        assert len(rows) == 1 and rows[0]["total"] == Decimal("40.00")
        assert rows[0]["venda_id"] is None
        venda = S.encaminhar(env,env["site.site"].browse([site_a.id]),rows[0]["id"])
        assert S.encaminhar(env,env["site.site"].browse([site_a.id]),rows[0]["id"]) == venda
        assert env["venda.pedido"].browse([venda]).estado == "rascunho"
    with make_env("B",allowed="AB") as env:
        assert not S.pedidos(env,env["site.site"].browse([site_b.id]),q=pedido)

    conn.execute("UPDATE mooduo_module_state SET state='uninstalled' WHERE name=%s",(S.MODULE,))
    try:
        assert 'href="' + loja + '"' not in browser.get(portal + "/").text
        assert browser.get(loja).status_code == 404
        assert browser.post(rota,data=checkout).status_code == 404
    finally:
        conn.execute("UPDATE mooduo_module_state SET state='installed' WHERE name=%s",(S.MODULE,))
        A.atualizar_modulos_ativos()
