"""Mapas de pagamento comerciais e cotação explícita antes de comprar."""
import secrets
from decimal import Decimal as D
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import configuracao as C, pagamento_promocao as PP, servico as S
from mooduo.addons.mooduo_ecommerce import mercadopago as MP, online as IP
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from mooduo.config import settings
from mooduo.seed import ADMIN_PASSWORD
from tests.test_ecommerce_site import _token
from tests.test_ecommerce_vinculo_comercial import como_admin
from tests.test_promocoes_cadastro import criar


def _forma(env, tipo):
    return env["pgto.forma"].create({"nome": tipo + " sintético " + uuid4().hex[:8], "tipo": tipo})


def _manual(env):
    return C.salvar_configuracao(env, "pagamentos", {"nome": "Manual sintético " + uuid4().hex[:8],
                                                     "ativo": "1"})


def test_formas_de_gateway_exatas_e_sem_inferencia(make_env, monkeypatch, companies):
    monkeypatch.setattr(settings, "scheduler_interval_seconds", 30)
    with make_env("A", allowed="AB") as env:
        from mooduo.orm import Filter

        site = env["site.site"].search(Filter.eq("company_id", env.company_id), limit=1)
        # Site fixtures may exist for both companies; choose only A.
        if not site:
            from mooduo.orm import Environment

            isolado = Environment(env.conn, user_id=None, company_id=env.company_id,
                                  company_ids=[env.company_id], node_id=env.node_id, node_tag=env.node_tag)
            isolado.apply_db_context()
            site = criar_site(isolado)
            env.apply_db_context()
        monkeypatch.setattr(IP, "_selecionada", lambda e: {"pix": True})
        monkeypatch.setattr(MP, "_ativa", lambda e: {"pix": True, "cartao": True})
        pix, cartao = _forma(env, "pix"), _forma(env, "cartao_credito")
        adm = como_admin(env)
        opc, fs = PP.cotar(env, IP.OPCAO)
        assert opc["componentes"] == ("cartao_credito", "pix") and fs == ()
        with pytest.raises(S.LojaErro, match="administrador"):
            PP.salvar(env, IP.OPCAO, {"pix": pix.id, "cartao_credito": cartao.id})
        with pytest.raises(S.LojaErro, match="compatível"):
            PP.salvar(adm, IP.OPCAO, {"pix": cartao.id, "cartao_credito": pix.id})
        estrangeiro = _forma(adm.with_company(companies["B"]), "pix")
        with pytest.raises(S.LojaErro, match="desta empresa"):
            PP.salvar(adm, MP.PIX, {"pix": estrangeiro.id})
        PP.salvar(adm, IP.OPCAO, {"pix": pix.id, "cartao_credito": None})
        assert PP.cotar(env, IP.OPCAO)[1] == ()
        PP.salvar(adm, IP.OPCAO, {"pix": pix.id, "cartao_credito": cartao.id})
        assert set(PP.cotar(env, IP.OPCAO)[1]) == {str(pix.id), str(cartao.id)}
        PP.salvar(adm, MP.PIX, {"pix": pix.id})
        PP.salvar(adm, MP.CARTAO, {"cartao_credito": cartao.id})
        assert PP.cotar(env, MP.PIX)[1] == (str(pix.id),)
        assert PP.cotar(env, MP.CARTAO)[1] == (str(cartao.id),)
        campanha, _, produto = criar(env, forma_ids=[pix.id])
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        quantidades = {produto.id: 1}
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=IP.OPCAO)[1] == D(50)
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=MP.PIX)[1] == D(45)
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=MP.CARTAO)[1] == D(50)
        assert not IP.opcoes(env, D("0.99")) and not MP.opcoes(env, D("0.99"))
        assert PP.cotar(env, uuid4())[1] == ()
        monkeypatch.setattr(IP, "_selecionada", lambda e: {"pix": False})
        assert PP.cotar(env, IP.OPCAO)[1] == (str(cartao.id),)
        pix.write({"ativo": False})
        assert PP.cotar(env, MP.PIX)[1] == ()
        assert PP.cotar(env, MP.CARTAO)[1] == (str(cartao.id),)


def test_manual_vinculo_revalida_e_nao_muda_pedido_aceito(make_env):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        forma = _forma(env, "outros")
        pagamento = _manual(env)
        outro = _manual(env)
        entrega = C.salvar_configuracao(env, "entregas", {"nome": "Retirada " + uuid4().hex[:8],
                                                          "tipo": "retirada", "valor": "0", "ativo": "1"})
        S.configurar_compra_visitante(env, site, True)
        campanha, _, produto = criar(env, forma_ids=[forma.id])
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        quantidades = {produto.id: 1}
        adm = como_admin(env)
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=pagamento)[1] == D(50)
        PP.salvar(adm, pagamento, {"manual": forma.id})
        assert S.carrinho(env, site, quantidades)[1] == D(50)
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=pagamento)[1] == D(45)
        assert S.carrinho(env, site, quantidades, pagamento_cotado_id=outro)[1] == D(50)
        args = {"chave": uuid4(), "quantidades": quantidades, "entrega_id": entrega, "pagamento_id": pagamento,
                "codigo_visitante": secrets.token_urlsafe(32), "dados": {"nome": "Cliente sintético",
                "email": "promocao-" + uuid4().hex + "@example.invalid", "telefone": "", "cep": "", "endereco": ""}}
        with pytest.raises(S.LojaErro, match="Confira os valores"):
            S.fechar(env, site, **args, total_exibido=D(45))
        with pytest.raises(S.LojaErro, match="Confira os valores"):
            S.fechar(env, site, **{**args, "pagamento_id": outro}, pagamento_cotado_id=pagamento, total_exibido=D(45))
        PP.salvar(adm, pagamento, {"manual": None})
        with pytest.raises(S.LojaErro, match="total mudou"):
            S.fechar(env, site, **args, pagamento_cotado_id=pagamento, total_exibido=D(45))
        PP.salvar(adm, pagamento, {"manual": forma.id})
        numero = S.fechar(env, site, **args, pagamento_cotado_id=pagamento, total_exibido=D(45))
        row = env.conn.execute("SELECT id,subtotal FROM ecommerce_pedido WHERE numero=%s", (numero,)).fetchone()
        assert row[1] == D(45)
        snapshot = env.conn.execute("SELECT snapshot FROM catalogo_promocao_uso WHERE referencia=%s",
                                    (str(row[0]),)).fetchone()[0]
        assert snapshot["documento"]["formas_pagamento"] == [str(forma.id)]
        assert snapshot["documento"]["pagamento_opcao_id"] == str(pagamento)
        PP.salvar(adm, pagamento, {"manual": None})
        assert S.fechar(env, site, **args, pagamento_cotado_id=pagamento, total_exibido=D(45)) == numero


def test_mapeamento_nativo_e_checkout_http(make_env):
    from mooduo.web.app import app

    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        criado = not site
        site = site or criar_site(env)
        visitante_anterior = S.compra_visitante_habilitada(env, site)
        publicar_site(env)
        base = f"/s/{site.subdominio}{S.LOJA}"
        forma = _forma(env, "outros")
        pagamento = _manual(env)
        entrega = C.salvar_configuracao(env, "entregas", {"nome": "Retirada cotação " + uuid4().hex[:8],
                                                          "tipo": "retirada", "valor": "0", "ativo": "1"})
        S.configurar_compra_visitante(env, site, True)
        campanha, _, produto = criar(env, forma_ids=[forma.id])
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        fid, pid, promo_id = forma.id, produto.id, campanha.id
    email = "cotacao-" + uuid4().hex + "@example.invalid"
    config = "/site/ecommerce/config/formas-promocionais"
    try:
        c = TestClient(app)
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get(config)
        assert r.status_code == 200 and str(pagamento) in r.text and config + "/novo" not in r.text
        assert c.get(f"{config}/{pagamento}").status_code == 200
        assert c.post(f"{config}/{pagamento}", data={"manual": str(fid)}, follow_redirects=False).status_code == 303
        assert str(fid) + '" selected' in c.get(f"{config}/{pagamento}").text
        c.cookies.set("o_cel", "1")
        assert 'aria-label="Ver como lista"' not in c.get(config + "?view=list").text
        visitante = TestClient(app)
        token = _token(visitante.get(f"{base}/produto/{pid}"))
        r = visitante.post(base + "/acao", data={"acao": "adicionar", "produto": str(pid),
                                                 "quantidade": "1", "loja_token": token})
        assert "R$ 50,00" in r.text and "Conferir preço para esta forma" in r.text
        dados = {"loja_token": _token(r), "acao": "fechar", "pagamento": str(pagamento),
                 "entrega": str(entrega), "comprar_visitante": "1", "subtotal": "50.00",
                 f"frete_{entrega}": "0", "nome": "Comprador sintético", "email": email}
        assert visitante.post(base + "/acao", data=dados).status_code == 422
        r = visitante.post(base + "/acao", data={**dados, "acao": "cotar_pagamento"})
        assert r.status_code == 200 and "R$ 45,00" in r.text and str(pagamento) + '" selected' in r.text
        with make_env("A") as env:
            assert not env.conn.execute("SELECT 1 FROM ecommerce_pedido WHERE email=%s", (email,)).fetchone()
        r = visitante.post(base + "/acao", data={**dados, "subtotal": "45.00"})
        assert r.status_code == 200 and "Nenhum pagamento foi feito" in r.text
    finally:
        with make_env("A", rollback=False) as env:
            # Esta fixture HTTP comita; remova somente a sua utilização e forma
            # sintéticas para não contaminar os testes de configuração padrão.
            refs = env.conn.execute("SELECT id FROM ecommerce_pedido WHERE company_id=%s AND email=%s",
                                    (env.company_id, email)).fetchall()
            for (ref,) in refs:
                usos = env.conn.execute("SELECT id FROM catalogo_promocao_uso WHERE company_id=%s "
                                        "AND canal='ecommerce' AND referencia=%s",
                                        (env.company_id, str(ref))).fetchall()
                for (uid,) in usos:
                    env.conn.execute("DELETE FROM catalogo_promocao_consumo WHERE company_id=%s AND uso_id=%s",
                                     (env.company_id, uid))
                    env.conn.execute("DELETE FROM catalogo_promocao_uso WHERE company_id=%s AND id=%s",
                                     (env.company_id, uid))
            env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND email=%s", (env.company_id, email))
            env.conn.execute("DELETE FROM ecommerce_pagamento_promocao WHERE company_id=%s AND opcao_id=%s", (env.company_id, pagamento))
            env.conn.execute("DELETE FROM ecommerce_forma_pagamento WHERE company_id=%s AND id=%s", (env.company_id, pagamento))
            env.conn.execute("DELETE FROM ecommerce_metodo_entrega WHERE company_id=%s AND id=%s", (env.company_id, entrega))
            env["catalogo.promocao"].browse(promo_id).transicionar("encerrada")
            env.conn.execute("DELETE FROM catalogo_promocao_forma WHERE promocao_id=%s AND forma_id=%s", (promo_id, fid))
            env.conn.execute("DELETE FROM pgto_forma WHERE company_id=%s AND id=%s", (env.company_id, fid))
            assert not env.conn.execute("SELECT 1 FROM pgto_forma WHERE id=%s", (fid,)).fetchone()
            env["core.produto"].browse(pid).archive()
            if criado:
                remover_site(env)
            else:
                env.conn.execute("UPDATE site_site SET checkout_visitante_habilitado=%s WHERE company_id=%s AND id=%s",
                                 (visitante_anterior, env.company_id, site.id))
