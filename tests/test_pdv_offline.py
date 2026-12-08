"""Caixa offline: envio das vendas feitas sem conexão (idempotente, sem bloqueio de estoque) e o service worker."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _forma, _loja, _produto


def _payload(caixa, sessao, produto, forma, qtd="2", valor="20.00"):
    return {"uuid": str(uuid.uuid4()), "caixa_id": str(caixa.id), "sessao_id": str(sessao.id),
            "itens": [{"produto_id": str(produto.id), "quantidade": qtd}],
            "pagamentos": [{"forma_id": str(forma.id), "valor": valor, "valor_recebido": valor}]}


def test_sincroniza_venda_offline_grava_paga_e_baixa_estoque(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, ponto = _loja(env)
        env["estoque.movimento"].create({"ponto_id": ponto.id, "produto_id": arroz.id, "tipo": "entrada",
                                         "quantidade": Decimal("10"), "origem": "teste"})
        dados = _payload(caixa, sessao, arroz, dinheiro)
        r = S.sincronizar_venda(env, dados)
        assert r["duplicada"] is False and r["numero"]
        venda = env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1)
        assert venda.estado == "paga" and venda.total_liquido == Decimal("20.00")
        saldo = sum((Decimal(str(m.quantidade)) for m in env["estoque.movimento"].search(
            Filter.and_(Filter.eq("produto_id", arroz.id), Filter.eq("ponto_id", ponto.id)), limit=100)), Decimal("0"))
        assert saldo == Decimal("8")


def test_sincronizacao_e_idempotente(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        dados = _payload(caixa, sessao, arroz, dinheiro, qtd="1", valor="10.00")
        primeira = S.sincronizar_venda(env, dados)
        segunda = S.sincronizar_venda(env, dados)
        assert segunda["duplicada"] is True and segunda["numero"] == primeira["numero"]
        assert env["pos.venda"].search_count(Filter.eq("uuid_local", uuid.UUID(dados["uuid"]))) == 1


def test_venda_de_sessao_fechada_e_aceita_como_recuperada_para_conciliar(make_env, monkeypatch):
    """Plano PDV E5/E6: a venda offline que chega depois do fechamento não é recusada. Fica na sessão em que
    aconteceu, sem reabrir o caixa, com a sessão de origem, a hora do envio e a conciliação do gerente."""
    from tests.test_pdv_fluxo import _liberar

    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("100")})
        dados = _payload(caixa, sessao, arroz, dinheiro, qtd="1", valor="10.00")
        r = S.sincronizar_venda(env, dados)
        assert r["duplicada"] is False and r["recuperada"] is True and r["numero"]
        venda = env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1)
        assert venda.estado == "paga" and venda.sessao_id == sessao.id
        assert venda.recuperada_de_sessao_id == sessao.id and venda.recuperada_em and venda.conciliacao == "pendente"
        assert "depois do fechamento do caixa" in (venda.aviso_sincronizacao or "")
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "fechada"      # o caixa não reabre
        # reenvio continua idempotente
        assert S.sincronizar_venda(env, dados)["duplicada"] is True
        _liberar(monkeypatch)                                     # pode cancelar, mas não é gerente
        monkeypatch.setattr(S, "e_gerente_da_loja", lambda env: False)
        with pytest.raises(ValueError, match="gerente"):
            S.conciliar_venda_recuperada(env, venda.id, "Dinheiro conferido na gaveta do dia seguinte.")
        monkeypatch.setattr(S, "e_gerente_da_loja", lambda env: True)  # o gerente aprova
        with pytest.raises(ValueError, match="pelo menos 10"):
            S.conciliar_venda_recuperada(env, venda.id, "ok")
        S.conciliar_venda_recuperada(env, venda.id, "Dinheiro conferido na gaveta do dia seguinte.")
        venda = env["pos.venda"].browse([venda.id])
        assert venda.conciliacao == "conciliada" and venda.conciliada_em and venda.conciliacao_nota


def test_venda_offline_de_outro_caixa_continua_recusada(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        outro, _s2, _p2 = _loja(env)
        with pytest.raises(ValueError, match="não existe nesta loja"):
            S.sincronizar_venda(env, _payload(outro, sessao, arroz, dinheiro, qtd="1", valor="10.00"))


def test_terminal_com_venda_em_andamento_nao_bloqueia_o_envio(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        S.venda_do_caixa(env, caixa.id)                 # a tela do caixa está com uma venda aberta
        r = S.sincronizar_venda(env, _payload(caixa, sessao, arroz, dinheiro, qtd="1", valor="10.00"))
        assert r["numero"] and r["duplicada"] is False


def test_envio_aceita_estoque_negativo_mesmo_com_bloqueio_ligado(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        monkeypatch.setattr(S, "_bloqueia_sem_estoque", lambda env: True)
        r = S.sincronizar_venda(env, _payload(caixa, sessao, arroz, dinheiro, qtd="3", valor="30.00"))
        assert r["numero"]


def test_service_worker_e_servido_com_escopo_do_pdv(make_env):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.get("/pdv/sw.js")
        assert r.status_code == 200
        assert r.headers["service-worker-allowed"] == "/pdv/"
        assert "caches.open" in r.text


def test_venda_offline_usa_o_preco_pago_e_avisa_quando_o_cadastro_mudou(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env, preco="10.00")
        caixa, sessao, _p = _loja(env)
        dados = _payload(caixa, sessao, arroz, dinheiro, qtd="2", valor="16.00")
        dados["itens"][0]["preco_unitario"] = "8.00"          # preço que o cliente pagou no navegador
        r = S.sincronizar_venda(env, dados)
        venda = env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1)
        assert r["numero"] and venda.total_liquido == Decimal("16.00")
        assert "Preço mudou" in (venda.aviso_sincronizacao or "")


def test_venda_offline_sem_mudanca_de_preco_nao_tem_aviso(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env, preco="10.00")
        caixa, sessao, _p = _loja(env)
        dados = _payload(caixa, sessao, arroz, dinheiro, qtd="1", valor="10.00")
        dados["itens"][0]["preco_unitario"] = "10.00"
        S.sincronizar_venda(env, dados)
        venda = env["pos.venda"].search(Filter.eq("uuid_local", uuid.UUID(dados["uuid"])), limit=1)
        assert not venda.aviso_sincronizacao
