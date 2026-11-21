"""Restaurante, incremento 1: cardápio, modificadores, mesas e comanda."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_pos_restaurant import servico as R
from mooduo.orm import Filter


def _mesa(env, nome):
    return env["rest.mesa"].create({"nome": nome, "lugares": 4})


def _hamburguer(env, nome="Hambúrguer", preco="30"):
    """Item com dois grupos: ponto da carne (obrigatório, 1) e adicionais (até 2, com preço)."""
    ponto = env["rest.grupo_mod"].create({"nome": "Ponto da carne", "minimo": 1, "maximo": 1})
    for n in ("Mal passado", "Ao ponto", "Bem passado"):
        env["rest.modificador"].create({"grupo_id": ponto.id, "nome": n, "preco_extra": 0})
    extra = env["rest.grupo_mod"].create({"nome": "Adicionais", "minimo": 0, "maximo": 2})
    bacon = env["rest.modificador"].create({"grupo_id": extra.id, "nome": "Bacon", "preco_extra": "4.50"})
    ovo = env["rest.modificador"].create({"grupo_id": extra.id, "nome": "Ovo", "preco_extra": "2"})
    queijo = env["rest.modificador"].create({"grupo_id": extra.id, "nome": "Queijo", "preco_extra": "3"})
    item = env["rest.item"].create({"nome": nome, "preco": preco, "estacao": "cozinha"})
    env["rest.item_grupo"].create({"item_id": item.id, "grupo_id": ponto.id, "sequencia": 10})
    env["rest.item_grupo"].create({"item_id": item.id, "grupo_id": extra.id, "sequencia": 20})
    ids = {m.nome: m.id for m in env["rest.modificador"].search(Filter.TRUE, limit=200)}
    return item, ids, (bacon, ovo, queijo)


def test_snapshot_de_preco_e_modificadores_sobrevive_a_mudanca_do_cardapio(make_env):
    with make_env("A") as env:
        item, ids, (bacon, ovo, _q) = _hamburguer(env)
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "M1").id)
        linha = R.adicionar_item(env, cmd.id, item.id, quantidade=2, modificadores=[ids["Ao ponto"], bacon.id])
        assert linha.preco_unitario == D("34.50") and linha.subtotal == D("69.00")
        assert [m["nome"] for m in linha.modificadores] == ["Ao ponto", "Bacon"]
        item.write({"preco": "99"})                                       # cardápio muda depois do pedido
        bacon.write({"preco_extra": "50", "nome": "Bacon crocante"})
        linha = env["rest.comanda_item"].browse([linha.id])
        assert linha.preco_unitario == D("34.50") and linha.modificadores[1]["nome"] == "Bacon"
        assert env["rest.comanda"].browse([cmd.id]).total == D("69.00")


def test_grupos_obrigatorio_maximo_e_opcao_de_outro_item(make_env):
    with make_env("A") as env:
        item, ids, (bacon, ovo, queijo) = _hamburguer(env)
        outro, ids2, _ = _hamburguer(env, "Outro prato")
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "M2").id)
        with pytest.raises(R.RestauranteErro, match="ao menos 1 em \"Ponto da carne\""):
            R.adicionar_item(env, cmd.id, item.id)
        with pytest.raises(R.RestauranteErro, match="no máximo 2 em \"Adicionais\""):
            R.adicionar_item(env, cmd.id, item.id, modificadores=[ids["Ao ponto"], bacon.id, ovo.id, queijo.id])
        with pytest.raises(R.RestauranteErro, match="não pertence"):
            R.adicionar_item(env, cmd.id, item.id, modificadores=[ids["Ao ponto"], ids2["Bem passado"]])
        with pytest.raises(R.RestauranteErro, match="maior que zero"):
            R.adicionar_item(env, cmd.id, item.id, quantidade=0, modificadores=[ids["Ao ponto"]])
        assert env["rest.comanda"].browse([cmd.id]).total == D("0")      # nada entrou


def test_disponibilidade_por_flag_e_por_horario(make_env):
    with make_env("A") as env:
        item = env["rest.item"].create({"nome": "Feijoada", "preco": "40"})
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "M3").id)
        item.write({"disponivel": False})
        with pytest.raises(R.RestauranteErro, match="não está disponível agora"):
            R.adicionar_item(env, cmd.id, item.id)
        item.write({"disponivel": True, "hora_inicio": "11:00", "hora_fim": "15:00"})
        assert R.item_disponivel_agora(item, dt.datetime(2026, 1, 1, 12, 0))
        assert not R.item_disponivel_agora(item, dt.datetime(2026, 1, 1, 16, 0))
        item.write({"hora_inicio": "22:00", "hora_fim": "02:00"})          # janela que vira a meia-noite
        assert R.item_disponivel_agora(item, dt.datetime(2026, 1, 1, 23, 30))
        assert R.item_disponivel_agora(item, dt.datetime(2026, 1, 2, 1, 0))
        assert not R.item_disponivel_agora(item, dt.datetime(2026, 1, 1, 12, 0))
        item.write({"hora_inicio": "7h"})
        with pytest.raises(R.RestauranteErro, match="HH:MM"):
            R.item_disponivel_agora(item)


def test_abrir_comanda_idempotente_e_regras_de_mesa(make_env):
    with make_env("A") as env:
        mesa = _mesa(env, "M4")
        a = R.abrir_comanda(env, mesa_id=mesa.id, client_request_id="term1-0001")
        b = R.abrir_comanda(env, mesa_id=mesa.id, client_request_id="term1-0001")      # reenvio do terminal
        assert a.id == b.id and env["rest.comanda"].search_count(Filter.eq("client_request_id", "term1-0001")) == 1
        with pytest.raises(R.RestauranteErro, match="já tem uma comanda aberta"):
            R.abrir_comanda(env, mesa_id=mesa.id)
        with pytest.raises(R.RestauranteErro, match="precisa de uma mesa"):
            R.abrir_comanda(env, tipo="salao")
        with pytest.raises(R.RestauranteErro, match="Só a comanda de salão"):
            R.abrir_comanda(env, tipo="retirada", mesa_id=mesa.id)
        ret = R.abrir_comanda(env, tipo="retirada", cliente_nome="Ana")
        assert ret.tipo == "retirada" and ret.nome and ret.nome != a.nome
        mesa.write({"ativo": False})
        with pytest.raises(R.RestauranteErro, match="inativa"):
            R.abrir_comanda(env, mesa_id=mesa.id, client_request_id="outra")


def test_envio_cancelamento_e_fechamento(make_env):
    with make_env("A") as env:
        pizza = env["rest.item"].create({"nome": "Pizza", "preco": "50"})
        suco = env["rest.item"].create({"nome": "Suco", "preco": "10", "estacao": "bar"})
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "M5").id)
        with pytest.raises(R.RestauranteErro, match="Não há itens novos"):
            R.enviar_a_cozinha(env, cmd.id)
        l1 = R.adicionar_item(env, cmd.id, pizza.id)
        l2 = R.adicionar_item(env, cmd.id, suco.id, quantidade=2)
        assert env["rest.comanda"].browse([cmd.id]).total == D("70.00")
        assert R.enviar_a_cozinha(env, cmd.id) == 2
        assert env["rest.comanda_item"].browse([l1.id]).enviado_em is not None
        R.cancelar_item(env, l2.id)                                     # enviado ainda cancela livre
        assert env["rest.comanda"].browse([cmd.id]).total == D("50.00")
        env["rest.comanda_item"].browse([l1.id]).write({"estado": "preparando"})
        with pytest.raises(R.RestauranteErro, match="só o gerente"):
            R.cancelar_item(env, l1.id)
        with pytest.raises(R.RestauranteErro, match="motivo"):
            R.cancelar_item(env, l1.id, gerente=True)
        with pytest.raises(R.RestauranteErro, match="ainda não entregue"):
            R.fechar_comanda(env, cmd.id)
        with pytest.raises(R.RestauranteErro, match="itens já preparados"):
            R.cancelar_comanda(env, cmd.id, motivo="cliente foi embora")
        env["rest.comanda_item"].browse([l1.id]).write({"estado": "entregue"})
        fechada = R.fechar_comanda(env, cmd.id)
        assert fechada.estado == "fechada" and fechada.fechada_em is not None
        with pytest.raises(R.RestauranteErro, match="não está aberta"):
            R.adicionar_item(env, cmd.id, pizza.id)


def test_cancelar_comanda_pede_motivo_e_zera(make_env):
    with make_env("A") as env:
        pizza = env["rest.item"].create({"nome": "Pizza 2", "preco": "50"})
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "M6").id)
        R.adicionar_item(env, cmd.id, pizza.id)
        with pytest.raises(R.RestauranteErro, match="motivo"):
            R.cancelar_comanda(env, cmd.id, motivo=" ")
        R.cancelar_comanda(env, cmd.id, motivo="Desistiu")
        c = env["rest.comanda"].browse([cmd.id])
        assert c.estado == "cancelada" and c.total == D("0") and c.motivo_cancelamento == "Desistiu"
        assert {i.estado for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id))} == {"cancelado"}
        R.abrir_comanda(env, mesa_id=c.mesa_id)                          # a mesa foi liberada


def test_isolamento_entre_empresas(make_env):
    with make_env("A") as a:
        item = a["rest.item"].create({"nome": "Só da A", "preco": "5"})
        cmd = R.abrir_comanda(a, tipo="retirada")
        with make_env("B") as b:                                         # o contexto da conexão passa a ser o da B
            assert not b["rest.item"].search(Filter.eq("nome", "Só da A"))
            with pytest.raises(R.RestauranteErro, match="não encontrada"):
                R.adicionar_item(b, cmd.id, item.id)


def test_telas_do_restaurante_abrem():
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for rota in ("/restaurante", "/restaurante/itens", "/restaurante/categorias", "/restaurante/modificadores",
                     "/restaurante/mesas"):
            r = c.get(rota)
            assert r.status_code == 200, rota
        assert "Comandas" in c.get("/restaurante").text


# ---------------------------------------------------------------- incremento 2: KDS
def _fila_pronta(env, nome="Mesa K"):
    pizza = env["rest.item"].create({"nome": "Pizza K", "preco": "50"})
    chope = env["rest.item"].create({"nome": "Chope K", "preco": "12", "estacao": "bar"})
    cmd = R.abrir_comanda(env, mesa_id=_mesa(env, nome).id)
    l1 = R.adicionar_item(env, cmd.id, pizza.id, observacao="sem cebola")
    l2 = R.adicionar_item(env, cmd.id, chope.id, quantidade=2)
    R.enviar_a_cozinha(env, cmd.id)
    return cmd, l1, l2


def test_fila_por_estacao_e_andamento_do_item(make_env):
    with make_env("A") as env:
        cmd, l1, l2 = _fila_pronta(env)
        todos = {i["descricao"]: i for i in R.fila_kds(env) if i["comanda"] == cmd.nome}
        assert set(todos) == {"Pizza K", "Chope K"}
        assert todos["Pizza K"]["mesa"] == "Mesa K" and todos["Pizza K"]["observacao"] == "sem cebola"
        assert todos["Chope K"]["quantidade"] == "2" and todos["Pizza K"]["espera_min"] == 0
        assert [i["descricao"] for i in R.fila_kds(env, "bar") if i["comanda"] == cmd.nome] == ["Chope K"]
        R.mover_item(env, l1.id, "iniciar")
        with pytest.raises(R.RestauranteErro, match="não está num estado"):
            R.mover_item(env, l1.id, "entregar")                          # ainda não está pronto
        R.mover_item(env, l1.id, "pronto")
        R.mover_item(env, l1.id, "voltar")
        assert env["rest.comanda_item"].browse([l1.id]).estado == "preparando"
        R.mover_item(env, l1.id, "pronto")
        R.mover_item(env, l1.id, "entregar")
        R.mover_item(env, l2.id, "pronto")                                # item rápido: direto de "enviado"
        R.mover_item(env, l2.id, "entregar")
        assert not [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome]   # saiu da tela da cozinha
        with pytest.raises(R.RestauranteErro, match="desconhecida"):
            R.mover_item(env, l1.id, "explodir")
        R.fechar_comanda(env, cmd.id)                                     # tudo entregue: agora fecha


def test_item_novo_nao_aparece_e_cancelado_some_da_fila(make_env):
    with make_env("A") as env:
        pizza = env["rest.item"].create({"nome": "Pizza N", "preco": "50"})
        cmd = R.abrir_comanda(env, mesa_id=_mesa(env, "Mesa N").id)
        l1 = R.adicionar_item(env, cmd.id, pizza.id)
        assert not [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome]   # só vai depois de enviado
        with pytest.raises(R.RestauranteErro, match="não está num estado"):
            R.mover_item(env, l1.id, "iniciar")
        R.enviar_a_cozinha(env, cmd.id)
        assert [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome]
        R.cancelar_item(env, l1.id)
        assert not [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome]
        cmd2 = R.abrir_comanda(env, tipo="delivery", cliente_nome="Zé")
        l2 = R.adicionar_item(env, cmd2.id, pizza.id)
        R.enviar_a_cozinha(env, cmd2.id)
        item = [i for i in R.fila_kds(env) if i["comanda"] == cmd2.nome][0]
        assert item["tipo"] == "delivery" and item["cliente"] == "Zé" and item["mesa"] == ""
        R.cancelar_comanda(env, cmd2.id, motivo="Cliente desistiu")        # cancelar a comanda tira da cozinha
        assert not [i for i in R.fila_kds(env) if i["comanda"] == cmd2.nome]
        _ = l2


def test_comanda_pela_tela_segue_as_mesmas_regras(make_env):
    with make_env("A") as env:
        mesa = _mesa(env, "Mesa T")
        c = env["rest.comanda"].create({"tipo": "salao", "mesa_id": mesa.id})      # como o formulário cria
        assert c.nome and c.aberta_em is not None and c.estado == "aberta"
        with pytest.raises(R.RestauranteErro, match="já tem uma comanda aberta"):
            env["rest.comanda"].create({"tipo": "salao", "mesa_id": mesa.id})
        with pytest.raises(R.RestauranteErro, match="precisa de uma mesa"):
            env["rest.comanda"].create({"tipo": "salao"})
        R.cancelar_comanda(env, c.id, motivo="teste")
        with pytest.raises(R.RestauranteErro, match="não está aberta"):
            env["rest.comanda"].browse([c.id]).write({"cliente_nome": "Ana"})


def test_kds_web_pagina_dados_acoes_e_websocket():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        item = env["rest.item"].create({"nome": f"Prato web {suf}", "preco": "20"})
        cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=f"Cli {suf}")
        linha = R.adicionar_item(env, cmd.id, item.id)
        R.enviar_a_cozinha(env, cmd.id)
        lid, cid_cmd = str(linha.id), str(cmd.id)
    with TestClient(app) as c:
        with pytest.raises(Exception):                                     # sem login o WebSocket é recusado
            with c.websocket_connect("/restaurante/kds/ws"):
                pass
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert "Tela da cozinha" in c.get("/restaurante/kds").text
        dados = c.get("/restaurante/kds/dados").json()["itens"]
        assert any(i["id"] == lid and i["estado"] == "enviado" for i in dados)
        with c.websocket_connect("/restaurante/kds/ws") as ws:
            assert ws.receive_text() == "pronto"
            assert c.post(f"/restaurante/kds/item/{lid}/iniciar").json() == {"ok": True}
            msgs = [ws.receive_text() for _ in range(3)]                   # o aviso chega (com "ping" no meio, se demorar)
            assert "mudou" in msgs
        erro = c.post(f"/restaurante/kds/item/{lid}/entregar")
        assert erro.status_code == 400 and "estado" in erro.json()["erro"]
        assert c.post(f"/restaurante/kds/item/{lid}/pronto").json()["ok"]
        assert "Lançar itens" in c.get(f"/restaurante/{cid_cmd}").text     # botões da comanda
        pagina = c.get(f"/restaurante/{cid_cmd}/lancar")
        assert pagina.status_code == 200 and f"Prato web {suf}" in pagina.text
        c.post(f"/restaurante/{cid_cmd}/cancelar", data={"motivo": "teste web"})
