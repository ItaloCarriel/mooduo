"""Configuração do e-commerce: entrega, preço, SKU e controle de acesso."""
import uuid
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_ecommerce import configuracao as cfg


def _salvar(env, secao, rid=None, **campos):
    return cfg.salvar_configuracao(env, secao, {"ativo": "1", **campos}, rid)


def test_entrega_por_cep_e_sem_exposicao_de_outra_empresa(make_env):
    with make_env("B", rollback=False) as env:
        outro = _salvar(env, "entregas", nome="Só B TESTE", tipo="retirada", valor="0")
    try:
        with make_env("A", allowed="AB") as env:
            assert outro not in {m["id"] for m in cfg.entregas_disponiveis(env, "76800-000")}
            entrega = _salvar(env, "entregas", nome="Entrega TESTE", tipo="entrega", valor="9,50")
            retirada = _salvar(env, "entregas", nome="Retirada TESTE", tipo="retirada", valor="0")
            assert {m["id"] for m in cfg.entregas_disponiveis(env, "invalid")} == {retirada}

            prefixo = _salvar(env, "cep", metodo_id=entrega, prefixo="768")
            assert cfg.entregas_disponiveis(env, "70000-000")[0]["id"] == retirada
            disponiveis = {m["id"]: m["valor"] for m in cfg.entregas_disponiveis(env, "76800-000")}
            assert disponiveis == {entrega: Decimal("9.50"), retirada: Decimal("0.00")}
            _salvar(env, "cep", prefixo, metodo_id=entrega, prefixo="768", ativo="0")
            assert {m["id"] for m in cfg.entregas_disponiveis(env, "76800000")} == {retirada}

            with pytest.raises(cfg.ConfiguracaoErro):
                _salvar(env, "cep", metodo_id=outro, prefixo="768")
            with pytest.raises(cfg.ConfiguracaoErro):
                _salvar(env, "entregas", nome="Inválido", tipo="retirada", valor="12")
    finally:
        with make_env("B", rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_metodo_entrega WHERE company_id=%s AND id=%s",
                             (env.company_id, outro))


def _produto(env, sku):
    return env["core.produto"].create({"company_id": env.company_id, "sku": sku,
                                       "nome": "Produto TESTE", "preco_base": Decimal("51.25")}).id


def test_lista_padrao_atributo_e_faixa_pertencem_ao_sku(make_env):
    with make_env("A") as env:
        p = _produto(env, "ECOMMERCE-CONFIG-TESTE")
        base = {p: Decimal("51.25"), uuid.uuid4(): Decimal("20")}
        assert cfg.precos_por_produto(env, base) == base

        lista1 = _salvar(env, "listas", nome="Lista 1", padrao="1")
        _salvar(env, "precos", lista_id=lista1, produto_id="ECOMMERCE-CONFIG-TESTE", valor="45,30")
        assert cfg.precos_por_produto(env, base) == {**base, p: Decimal("45.30")}
        lista2 = _salvar(env, "listas", nome="Lista 2", padrao="1")
        assert cfg.precos_por_produto(env, base) == base
        assert cfg.precos_por_produto(env, base, lista1)[p] == Decimal("45.30")
        _salvar(env, "listas", lista2, nome="Lista 2", padrao="1", ativo="0")
        assert cfg.precos_por_produto(env, base) == base

        cor = _salvar(env, "atributos", nome="Cor")
        _salvar(env, "valores", atributo_id=cor, produto_id="ECOMMERCE-CONFIG-TESTE", valor="Azul")
        assert cfg.atributos_publicos(env, [p]) == {p: [{"nome": "Cor", "valor": "Azul"}]}
        assert cfg.listar_configuracoes(env, "valores", "AZUL")[0]["produto_id_label"] == "ECOMMERCE-CONFIG-TESTE"

        _salvar(env, "opcoes", produto_id="ECOMMERCE-CONFIG-TESTE", minimo="2", maximo="5")
        assert cfg.opcoes_publicas(env, [p]) == {p: {"minimo": 2, "maximo": 5}}
        cfg.validar_quantidades(env, {p: 2})
        for q in (1, 6, True, "2"):
            with pytest.raises(cfg.ConfiguracaoErro):
                cfg.validar_quantidades(env, {p: q})
        assert cfg.listar_configuracoes(env, "opcoes", "não existe") == []


def test_formas_manuais_sem_tokens(make_env):
    with make_env("A") as env:
        _salvar(env, "pagamentos", nome="Na retirada", tipo="induzido-cartao")
        _salvar(env, "pagamentos", nome="Inativo", ativo="0")
        [forma] = cfg.pagamentos_disponiveis(env)
        assert forma["nome"] == "Na retirada"
        assert forma["tipo"] == "a_combinar"


def test_ficha_e_tokens_na_retaguarda(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import ecommerce_config_web as web
    from mooduo.web.app import app

    # Integrações usam app real; enquanto o módulo está em composição, não duplique rotas já registradas.
    if not any(getattr(route, "path", None) == web.BASE + "/{secao}" for route in app.routes):
        monkeypatch.setattr(app.router, "routes", list(app.router.routes))
        app.include_router(web.router)
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        tela = c.get(web.BASE + "/pagamentos/novo")
        assert tela.status_code == 200 and "não processa" in tela.text
        gravado = c.post(web.BASE + "/pagamentos", data={"nome": "Config teste HTTP", "ativo": "1"},
                         follow_redirects=False)
        assert gravado.status_code == 303
        assert "Config teste HTTP" in c.get(gravado.headers["location"]).text
        tokens = c.get(web.BASE + "/tokens")
        assert tokens.status_code == 200 and "tokenização" in tokens.text
        assert 'class="o-btn o-btn-primary"' not in tokens.text.split('data-control-panel', 1)[1].split('</div>', 1)[0]
        assert c.post(web.BASE + "/tokens", data={"token": "nao_aceitar"}).status_code == 404
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM ecommerce_forma_pagamento WHERE company_id=%s AND nome='Config teste HTTP'",
                         (env.company_id,))


def test_faixa_visual_por_sku_empresa_e_paleta(make_env):
    with make_env("A", allowed="AB") as env:
        p = _produto(env, "ECOMMERCE-FAIXA-TESTE")
        faixa = _salvar(env, "faixas-produtos", nome="Semana do Cliente", rotulo="Oferta", cor="verde")
        _salvar(env, "faixas-vinculos", faixa_id=faixa, produto_id="ECOMMERCE-FAIXA-TESTE")
        assert cfg.faixas_publicas(env, [p]) == {p: {"rotulo": "Oferta", "cor": "verde"}}
        assert cfg.listar_configuracoes(env, "faixas-produtos", "oferta")[0]["id"] == faixa
        assert cfg.listar_configuracoes(env, "faixas-vinculos", "semana")[0]["faixa_id_label"] == "Semana do Cliente"
        with pytest.raises(cfg.ConfiguracaoErro):
            _salvar(env, "faixas-produtos", nome="CSS indevido", rotulo="Oferta", cor="#00ffaa")
        with pytest.raises(cfg.ConfiguracaoErro):
            _salvar(env, "faixas-produtos", nome="Texto enorme", rotulo="a"*41, cor="azul")
        with make_env("B", allowed="AB") as outro:
            assert cfg.faixas_publicas(outro, [p]) == {}
            with pytest.raises(cfg.ConfiguracaoErro):
                _salvar(outro, "faixas-vinculos", faixa_id=faixa, produto_id="ECOMMERCE-FAIXA-TESTE")
        _salvar(env, "faixas-produtos", faixa, nome="Semana do Cliente", rotulo="Oferta", cor="verde", ativo="0")
        assert cfg.faixas_publicas(env, [p]) == {}
