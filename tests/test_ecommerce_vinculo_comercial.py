"""Contas públicas só recebem benefício por vínculo explícito, nunca pelo e-mail."""
from decimal import Decimal as D
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import conta as A, configuracao as C, servico as S, vinculo_comercial as V
from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa
from mooduo.orm import Environment
from mooduo.seed import ADMIN_PASSWORD
from tests.test_promocoes_cadastro import criar


def como_admin(env):
    uid = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    e = Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                    node_id=env.node_id, node_tag=env.node_tag)
    e.apply_db_context()
    return e


def conta_e_parceiro(env, site):
    email = f"promocao-{uuid4().hex}@example.invalid"
    token = A.cadastrar(env, site, nome="Comprador sintético", email=email,
                        senha="senha-sintetica-123", ip="192.0.2.89")
    cid = A.cliente_atual(env, site, token)["id"]
    grupo = env["clientes.grupo"].create({"company_id": env.company_id, "descricao": "Fidelidade " + uuid4().hex[:8]})
    parceiro = env["core.parceiro"].create({"company_id": env.company_id, "nome": "Cliente fidelidade",
                                          "email": email, "grupo_cliente_id": grupo.id, "eh_cliente": True})
    return token, cid, parceiro, grupo


def test_conta_com_grupo_desconto_e_checkout_revalida(make_env):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        token, cid, parceiro, grupo = conta_e_parceiro(env, site)
        campanha, _, produto = criar(env, grupo_cliente_id=grupo.id)
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        quantidades = {produto.id: 1}
        # Mesmo e-mail não é vínculo.
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(50)
        with pytest.raises(S.LojaErro, match="administrador"):
            V.vincular(env, site, cid, parceiro.id)
        admin = como_admin(env)
        V.vincular(admin, site, cid, parceiro.id)
        assert V.identidade(env, site, token) == {"cliente_loja_id": str(cid), "parceiro_id": str(parceiro.id),
                                                "grupo_cliente_id": str(grupo.id)}
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(45)
        assert S.carrinho(env, site, quantidades, cliente_token="0"*64)[1] == D(50)
        assert S.carrinho(env, site, quantidades)[1] == D(50)
        entrega = C.salvar_configuracao(env, "entregas", {"nome": "Retirada sintética " + uuid4().hex[:6],
                                                        "tipo": "retirada", "valor": "0", "ativo": "1"})
        pagamento = C.salvar_configuracao(env, "pagamentos", {"nome": "Manual " + uuid4().hex[:6],
                                                            "tipo": "a_combinar", "ativo": "1"})
        args = {"chave": uuid4(), "quantidades": quantidades, "dados": {"nome": "Comprador sintético",
                "email": "", "telefone": "", "cep": "", "endereco": ""},
                "entrega_id": entrega, "pagamento_id": pagamento, "cliente_token": token}
        V.vincular(admin, site, cid, None)
        with pytest.raises(S.LojaErro, match="total mudou"):
            S.fechar(env, site, **args, total_exibido=D(45))
        V.vincular(admin, site, cid, parceiro.id)
        numero = S.fechar(env, site, **args, total_exibido=D(45))
        pid, subtotal = env.conn.execute("SELECT id,subtotal FROM ecommerce_pedido WHERE numero=%s", (numero,)).fetchone()
        assert subtotal == D(45)
        snapshot = env.conn.execute("SELECT snapshot FROM catalogo_promocao_uso WHERE referencia=%s", (str(pid),)).fetchone()[0]
        assert snapshot["documento"]["parceiro_id"] == str(parceiro.id)
        assert snapshot["documento"]["grupo_cliente_id"] == str(grupo.id)
        assert token not in str(snapshot)
        # Alterar o vínculo após aceitar um pedido não muda o preço comprado.
        V.vincular(admin, site, cid, None)
        assert S.fechar(env, site, **args, total_exibido=D(45)) == numero
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(50)


def test_vinculo_isolado_e_conta_revogada(make_env, companies):
    with make_env("A", allowed="AB") as env:
        # search() do ORM enxerga todas as empresas permitidas, não apenas a ativa.
        # Prepare cada site com domínio isolado, depois teste com acesso às duas.
        def site_exclusivo(empresa):
            isolado = Environment(env.conn, user_id=None, company_id=empresa, company_ids=[empresa],
                                  node_id=env.node_id, node_tag=env.node_tag)
            isolado.apply_db_context()
            return site_da_empresa(isolado) or criar_site(isolado)

        site = site_exclusivo(companies["A"])
        token, cid, parceiro, grupo = conta_e_parceiro(env, site)
        outro_site = site_exclusivo(companies["B"])
        assert outro_site.id != site.id and outro_site.company_id == companies["B"]
        admin = como_admin(env)
        outra = admin.with_company(companies["B"])
        assert admin.company_ids == env.company_ids
        outro_parceiro = outra["core.parceiro"].create({"company_id": outra.company_id, "nome": "Outra empresa"})
        with pytest.raises(S.LojaErro, match="cliente ativo desta empresa"):
            V.vincular(admin, site, cid, outro_parceiro.id)
        with pytest.raises(S.LojaErro, match="não pertence"):
            V.vincular(admin, outro_site, cid, parceiro.id)
        V.vincular(admin, site, cid, parceiro.id)
        assert not V.identidade(outra, outro_site, token)
        grupo.archive()
        assert "grupo_cliente_id" not in V.identidade(env, site, token)
        A.sair(env, site, token)
        assert not V.identidade(env, site, token)


def test_telas_vinculos_nativas_admin(make_env):
    from mooduo.web.app import app
    from mooduo.addons.mooduo_website.servico import remover_site

    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        criado = not site
        site = site or criar_site(env)
        token, cid, parceiro, grupo = conta_e_parceiro(env, site)
        oid, gid = parceiro.id, grupo.id
    base = "/site/ecommerce/config/vinculos-comerciais"
    try:
        with TestClient(app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            r = c.get(base + "?view=list")
            assert r.status_code == 200
            assert "Vínculos comerciais" in r.text and base + "/novo" not in r.text
            assert str(cid) in r.text
            detalhe = c.get(f"{base}/{cid}")
            assert detalhe.status_code == 200 and "Cliente ERP" in detalhe.text
            assert "no-store" in detalhe.headers["Cache-Control"] and "senha_hash" not in detalhe.text
            r = c.post(f"{base}/{cid}", data={"parceiro_id": str(oid)}, follow_redirects=False)
            assert r.status_code == 303
            assert str(oid) + '" selected' in c.get(f"{base}/{cid}").text
            assert str(cid) in c.get(base + "?f=vinculado").text
            c.cookies.set("o_cel", "1")
            r = c.get(base + "?view=list")
            assert r.status_code == 200 and 'aria-label="Ver como lista"' not in r.text
            assert 'aria-label="Ver como kanban"' in r.text
            c.post(f"{base}/{cid}", data={"parceiro_id": ""})
        with make_env("A") as env:
            assert "parceiro_id" not in V.identidade(env, site_da_empresa(env), token)
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_cliente WHERE company_id=%s AND id=%s", (env.company_id, cid))
            env["core.parceiro"].browse(oid).archive()
            env["clientes.grupo"].browse(gid).archive()
            if criado:
                remover_site(env)


def test_campanha_identificado_exige_vinculo_ativo_e_nao_generico(make_env):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        token, cid, parceiro, _grupo = conta_e_parceiro(env, site)
        campanha, _, produto = criar(env, exige_cliente_identificado=True)
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        quantidades = {produto.id: 1}
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(50)
        admin = como_admin(env)
        generico = env["core.parceiro"].create({"nome": "Consumidor final", "eh_cliente": True})
        V.vincular(admin, site, cid, generico.id)
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(50)
        V.vincular(admin, site, cid, parceiro.id)
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(45)
        assert S.carrinho(env, site, quantidades)[1] == D(50)
        parceiro.write({"ativo": False})
        assert S.carrinho(env, site, quantidades, cliente_token=token)[1] == D(50)
