"""Correções da auditoria (SM-47) em Cadastros: validações de cliente e produto, título do usuário e ?offset= inválido."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient


def _pessoa(env, **kw):
    return env["core.parceiro"].create({"nome": "Cliente Fix", "tipo_pessoa": "fisica", **kw})


@pytest.mark.parametrize("campo,valor,trecho", [
    ("email", "abc", "E-mail inválido"),
    ("telefone", "abc", "telefone só aceita"),
    ("telefone_2", "9999-AAAA", "telefone só aceita"),
    ("cep", "abc", "CEP precisa ter 8"),
    ("cep", "123", "CEP precisa ter 8"),
    ("nascimento", "2099-01-01", "no futuro"),
    ("quantidade_filhos", -2, "filhos"),
])
def test_cliente_recusa_contato_invalido(make_env, campo, valor, trecho):
    with make_env("A") as env:
        with pytest.raises(ValueError, match=trecho):
            _pessoa(env, **{campo: valor})


def test_cliente_aceita_contato_normal(make_env):
    with make_env("A") as env:
        p = _pessoa(env, email="maria@loja.com.br", telefone="(69) 99999-0000", cep="76800-000", quantidade_filhos=2)
        assert p.email == "maria@loja.com.br" and p.telefone == "(69) 99999-0000"
        assert _pessoa(env, nome="Sem contato").id


@pytest.mark.parametrize("vals,trecho", [
    ({"estoque_minimo": D("-3")}, "estoque mínimo"),
    ({"estoque_maximo": D("-1")}, "estoque máximo"),
    ({"desconto_maximo_percentual": D("150")}, "desconto máximo"),
    ({"desconto_avista_percentual": D("-1")}, "desconto à vista"),
    ({"gtin": "123"}, "GTIN"),
])
def test_produto_recusa_numeros_invalidos(make_env, vals, trecho):
    with make_env("A") as env:
        with pytest.raises(ValueError, match=trecho):
            env["core.produto"].create({"sku": "FIXCAD-1", "nome": "Produto Fix", "preco_base": D("10"), **vals})


def test_produto_aceita_gtin_valido_ou_marcado_como_interno(make_env):
    with make_env("A") as env:
        env["core.produto"].create({"sku": "FIXCAD-2", "nome": "Com GTIN", "preco_base": D("10"), "gtin": "7891000100103"})
        env["core.produto"].create({"sku": "FIXCAD-3", "nome": "Interno", "preco_base": D("10"), "gtin": "123",
                                    "nao_valida_gtin": True, "estoque_minimo": D("0"), "desconto_maximo_percentual": D("100")})


def test_titulo_do_usuario_nao_repete_login(make_env):
    with make_env("A") as env:
        mesmo = env["core.user"].create({"login": "fix.mesmo", "nome": "fix.mesmo", "company_id": env.company_id,
                                         "company_ids": [("set", [env.company_id])], "nova_senha": "segredo123"})
        outro = env["core.user"].create({"login": "fix.outro", "nome": "Maria Fix", "company_id": env.company_id,
                                         "company_ids": [("set", [env.company_id])], "nova_senha": "segredo123"})
        assert mesmo.display_name == "fix.mesmo" and outro.display_name == "Maria Fix (fix.outro)"


def test_offset_invalido_volta_para_a_primeira_pagina():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get("/clientes?offset=abc&f=clientes", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/clientes?f=clientes"
        assert c.get("/clientes?offset=abc", follow_redirects=False).headers["location"] == "/clientes"
        assert c.get("/clientes?offset=0").status_code == 200
        assert c.get("/clientes?offset=abc", headers={"accept": "application/json"}, follow_redirects=False).status_code == 422
