"""Defensive tests for external session transitions (all identities synthetic)."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_website import portal_contas as P
from mooduo.addons.mooduo_website.servico import criar_site, remover_site, site_da_empresa
from mooduo.web import ecommerce_web as loja, portal_web as portal


def test_login_loja_revoga_portal_sem_limpar_itens_nem_outro_site(monkeypatch):
    chamadas = []
    site, outro = SimpleNamespace(id=uuid4()), uuid4()
    monkeypatch.setattr(portal.contas, "sair", lambda e, s, token: chamadas.append((s.id, token)))
    monkeypatch.setattr(loja.A, "sair", lambda e, s, token: chamadas.append((s.id, token)))
    dados = {"site": str(site.id), "cliente_token": "loja-antes", "token": "csrf-antes",
             "itens": {"produto": 2}, "ultimo": "pedido-antigo", "fretes": {"valor": 10}}
    request = SimpleNamespace(session={
        portal.SESSAO: {str(site.id): {"token": "portal-antes"}, str(outro): {"token": "outro"}},
        loja.SESSAO: dados,
    })
    loja._login_ok(None, site, request, dados, "loja-depois")
    assert chamadas == [(site.id, "portal-antes"), (site.id, "loja-antes")]
    assert request.session[portal.SESSAO] == {str(outro): {"token": "outro"}}
    assert dados["cliente_token"] == "loja-depois" and dados["itens"] == {"produto": 2}
    assert dados["token"] != "csrf-antes"
    assert "ultimo" not in dados and "fretes" not in dados


def test_resumo_nao_consulta_pedido_de_sessao_loja_sem_vinculo():
    class SemConsulta:
        def execute(self, *args):
            pytest.fail("Conta Portal sem vinculo nao deve consultar pedidos da loja.")

    assert portal._documentos_loja(SimpleNamespace(conn=SemConsulta()), None, {
        "parceiro_id": uuid4(), "tipo": "portal", "nome": "Contato sintetico",
    }) == []


def test_login_antigo_nao_atravessa_redefinicao_concorrente(make_env, monkeypatch):
    email = f"concorrencia-{uuid4().hex}@example.invalid"
    senha = "antiga-senha-testes-1"
    iniciou, verificou = Event(), Event()
    verificar = P.verify_password

    def registrar(*args):
        verificou.set()
        return verificar(*args)

    monkeypatch.setattr(P, "verify_password", registrar)
    with make_env("A", rollback=False) as criar:
        empresa = criar.company_id
        site_anterior = site_da_empresa(criar)
        site = site_anterior or criar_site(criar)
        parceiro = criar["core.parceiro"].create({"nome": "Contato sintetico", "email": email})
        convite = P.convidar(criar, site, parceiro.id)
        P.aceitar(criar, site, token=convite["token"], finalidade="convite", senha=senha)
        reset = P.redefinir(criar, site, email)

    def entrar_antigo():
        with db.pooled_env(user_id=None, company_id=empresa, company_ids=[empresa]) as env:
            site = site_da_empresa(env)
            iniciou.set()
            return P.entrar(env, site, email, senha)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with make_env("A", rollback=False) as env:
                site = site_da_empresa(env)
                novo = P.aceitar(env, site, token=reset["token"], finalidade="redefinir", senha=senha + "-nova")
                futuro = pool.submit(entrar_antigo)
                assert iniciou.wait(10)
                passou_durante_reset = verificou.wait(.75)
            with pytest.raises(P.PortalErro):
                futuro.result(timeout=10)
            assert not passou_durante_reset
        with make_env("A") as env:
            assert P.identidade(env, site_da_empresa(env), token=novo)
    finally:
        with make_env("A", rollback=False) as env:
            env["core.parceiro"].browse([parceiro.id]).archive()
            if not site_anterior:
                remover_site(env)
