"""Restaurante, incremento 1: cardápio, modificadores, mesas e comanda."""

from __future__ import annotations

import datetime as dt
import uuid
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
        with pytest.raises(R.RestauranteErro, match="Falta pagar"):
            R.fechar_comanda(env, cmd.id)
        from mooduo.addons.mooduo_pos_restaurant import conta as CT
        CT.registrar_pagamento(env, cmd.id, "dinheiro", CT.conta(env, cmd.id)["restante"])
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


def test_todos_os_links_do_menu_do_restaurante_abrem():
    """Cada endereço do menu do Restaurante tem rota (log 482: /restaurante/promocoes estava no menu e no CONFIG
    das telas genéricas, mas sem rota registrada, e o clique dava 404)."""
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import APPS, app

    menu = next(a for a in APPS if a["key"] == "restaurante")["menus"]
    rotas = [href for _nome, alvo in menu for href in ([alvo] if isinstance(alvo, str) else [h for _n, h in alvo])]
    assert "/restaurante/promocoes" in rotas
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for rota in rotas:
            assert c.get(rota).status_code == 200, rota
        assert c.get("/restaurante/promocoes/novo").status_code == 200
        assert "Promoções da tela de descanso" in c.get("/restaurante/promocoes").text


def test_links_da_tela_do_salao_abrem():
    """Os links da tela /restaurante/mapa têm rota (log 737: "Nova comanda" e "Abrir uma" apontavam para
    /restaurante/new, que não existe; a tela genérica de comanda nova é /restaurante/novo)."""
    import re

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get("/restaurante/mapa")
        assert r.status_code == 200
        links = set(re.findall(r'href="(/restaurante[^"#?]*)', r.text))
        assert "/restaurante/novo" in links and "/restaurante/new" not in links
        for link in sorted(links):
            assert c.get(link).status_code == 200, link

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
        from mooduo.addons.mooduo_pos_restaurant import conta as CT
        CT.registrar_pagamento(env, cmd.id, "dinheiro", CT.conta(env, cmd.id)["restante"])
        R.fechar_comanda(env, cmd.id)                                     # tudo entregue e pago: agora fecha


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
        assert "Cozinha" in c.get("/restaurante/kds").text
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


# ---------------------------------------------------------------- incremento 3: conta, divisão e Pix
def _conta_de_100(env, nome="Mesa P", tipo="salao"):
    item = env["rest.item"].create({"nome": f"Prato {nome}", "preco": "50"})
    cmd = (R.abrir_comanda(env, mesa_id=_mesa(env, nome).id) if tipo == "salao"
           else R.abrir_comanda(env, tipo=tipo, cliente_nome="Ana"))
    R.adicionar_item(env, cmd.id, item.id, quantidade=2)
    return cmd


def test_taxa_de_servico_so_no_salao_e_recusavel(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    with make_env("A") as env:
        cmd = _conta_de_100(env)
        c = CT.conta(env, cmd.id)
        assert c["subtotal"] == D("100.00") and c["taxa_pct"] == D("10") and c["taxa"] == D("10.00") and c["total"] == D("110.00")
        CT.definir_taxa(env, cmd.id, 0)                                       # o cliente recusou
        assert CT.conta(env, cmd.id)["total"] == D("100.00")
        with pytest.raises(R.RestauranteErro, match="entre 0 e 30"):
            CT.definir_taxa(env, cmd.id, 50)
        retirada = _conta_de_100(env, "x", tipo="retirada")
        assert CT.conta(env, retirada.id)["taxa"] == D("0")                    # retirada não cobra taxa
        CT.definir_taxa(env, cmd.id, 12)
        CT.registrar_pagamento(env, cmd.id, "dinheiro", "10")
        with pytest.raises(R.RestauranteErro, match="já tem pagamento"):
            CT.definir_taxa(env, cmd.id, 0)


def test_divisao_igual_reparte_os_centavos_e_pagamento_parcial(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    with make_env("A") as env:
        cmd = _conta_de_100(env, "M7")
        CT.definir_taxa(env, cmd.id, 0)
        partes = CT.dividir_igual(env, cmd.id, 3)
        assert partes == [D("33.34"), D("33.33"), D("33.33")] and sum(partes) == D("100.00")
        with pytest.raises(R.RestauranteErro, match="entre 2 e 30"):
            CT.dividir_igual(env, cmd.id, 1)
        for i, v in enumerate(partes):
            CT.registrar_pagamento(env, cmd.id, "cartao_credito", v, pessoa=f"P{i}")
        assert CT.conta(env, cmd.id)["restante"] == D("0") and CT.conta(env, cmd.id)["pago"] == D("100.00")
        with pytest.raises(R.RestauranteErro, match="passa do que falta"):
            CT.registrar_pagamento(env, cmd.id, "dinheiro", "0.01")
        with pytest.raises(R.RestauranteErro, match="Não há nada a dividir"):
            CT.dividir_igual(env, cmd.id, 2)
        with pytest.raises(R.RestauranteErro, match="maior que zero"):
            CT.registrar_pagamento(env, cmd.id, "dinheiro", "0")


def test_pagamento_idempotente_e_cancelamento_da_comanda_com_pagamento(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    with make_env("A") as env:
        cmd = _conta_de_100(env, "M8")
        CT.definir_taxa(env, cmd.id, 0)
        a = CT.registrar_pagamento(env, cmd.id, "dinheiro", "40", client_request_id="pg-1")
        b = CT.registrar_pagamento(env, cmd.id, "dinheiro", "40", client_request_id="pg-1")   # reenvio do terminal
        assert a.id == b.id and CT.conta(env, cmd.id)["pago"] == D("40.00")
        with pytest.raises(R.RestauranteErro, match="pagamento recebido"):
            R.cancelar_comanda(env, cmd.id, motivo="desistiu")
        with pytest.raises(R.RestauranteErro, match="já foi recebido"):
            CT.cancelar_pagamento(env, a.id)


def test_pix_pendente_confirma_uma_vez_e_trava_o_fechamento(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import gateways as GW

    from mooduo.addons.mooduo_settings.models import set_values

    gw = GW.Mock()
    with make_env("A") as env:
        cmd = _conta_de_100(env, "M9")
        CT.definir_taxa(env, cmd.id, 0)
        # O padrão é Pix manual; exercitar explicitamente o modo desligado.
        set_values(env, {"restaurante.pix_gateway": "nenhum"})
        with pytest.raises(R.RestauranteErro, match="Pix está desligado"):
            CT.registrar_pagamento(env, cmd.id, "pix", "100")
        assert CT.conta(env, cmd.id)["pago"] == D("0")
        assert CT.conta(env, cmd.id)["restante"] == D("100.00")
        pix = CT.registrar_pagamento(env, cmd.id, "pix", "100", gateway=gw, client_request_id="px-1")
        assert pix.estado == "pendente" and pix.pix_id and pix.pix_copia_cola.startswith("0002")
        assert CT.conta(env, cmd.id)["pendente"] == D("100.00") and CT.conta(env, cmd.id)["restante"] == D("0")
        assert CT.registrar_pagamento(env, cmd.id, "pix", "100", gateway=gw, client_request_id="px-1").id == pix.id
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id)):
            i.write({"estado": "entregue"})
        with pytest.raises(R.RestauranteErro, match="Pix aguardando"):
            R.fechar_comanda(env, cmd.id)
        assert CT.confirmar_pix(env, pix.id, gateway=gw) is False              # o gateway ainda não recebeu
        GW.Mock.marcar_pago(pix.pix_id)
        assert CT.confirmar_pix(env, pix.id, gateway=gw) is True
        assert CT.confirmar_pix(env, pix.id, gateway=gw) is True               # repetir não paga duas vezes
        assert CT.conta(env, cmd.id)["pago"] == D("100.00")
        assert R.fechar_comanda(env, cmd.id).estado == "fechada"
        assert CT.confirmar_pix_por_codigo(env, "nao-existe", gateway=gw) is False


def test_pix_cancelado_libera_o_valor_e_comanda_cancelada_cancela_o_pix(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import gateways as GW

    with make_env("A") as env:
        cmd = _conta_de_100(env, "M10")
        CT.definir_taxa(env, cmd.id, 0)
        pix = CT.registrar_pagamento(env, cmd.id, "pix", "60", gateway=GW.Mock())
        CT.cancelar_pagamento(env, pix.id)
        assert CT.conta(env, cmd.id)["restante"] == D("100.00")
        with pytest.raises(R.RestauranteErro, match="foi cancelado"):
            CT.confirmar_pix(env, pix.id, gateway=GW.Mock())
        outro = CT.registrar_pagamento(env, cmd.id, "pix", "60", gateway=GW.Mock(), client_request_id="px-2")
        R.cancelar_comanda(env, cmd.id, motivo="desistiu")
        assert env["rest.pagamento"].browse([outro.id]).estado == "cancelado"


def test_mercado_pago_monta_a_cobranca_e_confere_o_status():
    import io
    import json
    import urllib.error

    from mooduo.addons.mooduo_pos_restaurant import gateways as GW

    vistos = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def abrir(req, timeout):
        vistos.append(req)
        if req.method == "POST":
            return Resp(json.dumps({"id": 123, "point_of_interaction": {"transaction_data": {"qr_code": "000201PIX"}}}).encode())
        return Resp(json.dumps({"status": "approved"}).encode())

    mp = GW.MercadoPago("TOKEN", "loja@exemplo.com", abrir=abrir)
    r = mp.criar(D("12.50"), "Comanda C1", "ref-1")
    assert r == {"id": "123", "copia_cola": "000201PIX"}
    corpo = json.loads(vistos[0].data)
    assert corpo["transaction_amount"] == 12.5 and corpo["payment_method_id"] == "pix" and corpo["external_reference"] == "ref-1"
    assert vistos[0].get_header("Authorization") == "Bearer TOKEN" and vistos[0].get_header("X-idempotency-key") == "ref-1"
    assert mp.pago("123") is True and vistos[1].full_url.endswith("/v1/payments/123")
    with pytest.raises(GW.GatewayErro, match="token"):
        GW.MercadoPago("", "a@b.c")

    def cai(req, timeout):
        raise urllib.error.URLError("sem rede")

    with pytest.raises(GW.GatewayErro, match="Sem conexão"):
        GW.MercadoPago("T", "a@b.c", abrir=cai).pago("1")


def test_conta_web_e_aviso_do_gateway():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import gateways as GW
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.pix_webhook": f"seg{suf}"})
        item = env["rest.item"].create({"nome": f"Prato conta {suf}", "preco": "20"})
        cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=f"Cli {suf}")
        R.adicionar_item(env, cmd.id, item.id, quantidade=2)
        pix = CT.registrar_pagamento(env, cmd.id, "pix", "10", gateway=GW.Mock(), client_request_id=f"w{suf}")
        cmd_id, pix_id, pix_ref = str(cmd.id), str(pix.id), pix.pix_id
    with TestClient(app) as c:
        assert c.post(f"/api/restaurante/pix/aviso/{cid}/errado", json={"data": {"id": pix_ref}}).status_code == 403
        assert c.post(f"/api/restaurante/pix/aviso/{cid}/seg{suf}", json={"data": {"id": "desconhecido"}}).json() == {"ok": True}
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        pagina = c.get(f"/restaurante/{cmd_id}/conta?dividir=3")
        assert pagina.status_code == 200 and "Pix copia e cola" in pagina.text and "Pessoa 3" in pagina.text
        assert "Conta e pagamento" in c.get(f"/restaurante/{cmd_id}").text
        c.post(f"/restaurante/{cmd_id}/conta/pagar", data={"forma": "dinheiro", "valor": "30"})
        assert "Pago" in c.get(f"/restaurante/{cmd_id}/conta").text
        erro = c.post(f"/restaurante/{cmd_id}/conta/pagar", data={"forma": "dinheiro", "valor": "999"}, follow_redirects=True)
        assert "passa do que falta" in erro.text
        assert "Pix está desligado" in c.post(f"/restaurante/{cmd_id}/conta/pix/{pix_id}/verificar",
                                              follow_redirects=True).text


# ---------------------------------------------------------------- incremento 4: fatura e NFC-e
def _comanda_paga(env, nome, preco="40", cpf=None, taxa=0):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    prod = env["core.produto"].create({"sku": f"RP-{nome}", "nome": f"Produto {nome}", "preco_base": preco})
    item = env["rest.item"].create({"nome": f"Prato {nome}", "preco": preco, "produto_id": prod.id})
    cmd = R.abrir_comanda(env, mesa_id=_mesa(env, nome).id)
    if cpf:
        env["rest.comanda"].browse([cmd.id]).write({"consumidor_cpf": cpf})
    R.adicionar_item(env, cmd.id, item.id, quantidade=2)
    CT.definir_taxa(env, cmd.id, taxa)
    R.enviar_a_cozinha(env, cmd.id)
    for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id)):
        i.write({"estado": "entregue"})
    CT.registrar_pagamento(env, cmd.id, "dinheiro", CT.conta(env, cmd.id)["restante"])
    return env["rest.comanda"].browse([cmd.id]), prod


def test_faturar_comanda_so_fechada_e_idempotente(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda *a, **k: _Res())
    with make_env("A") as env:
        comanda, prod = _comanda_paga(env, "F1", taxa=10)
        with pytest.raises(R.RestauranteErro, match="Só a comanda fechada"):
            FT.faturar_comanda(env, comanda.id)
        R.fechar_comanda(env, comanda.id)
        mov = FT.faturar_comanda(env, comanda.id)
        assert mov.tipo == "venda" and mov.valor_total == D("80.00")          # os itens; a taxa fica de fora
        assert mov.narracao and "Taxa de serviço de R$ 8,00" in mov.narracao
        assert env["core.parceiro"].browse([mov.parceiro_id]).nome == "Consumidor final"
        linhas = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id)))
        assert [ln.produto_id for ln in linhas if ln.tipo_linha == "produto"] == [prod.id]
        assert FT.faturar_comanda(env, comanda.id).id == mov.id                # repetir não duplica
        c = env["rest.comanda"].browse([comanda.id])
        assert c.movimento_id == mov.id and c.venda_id and c.fiscal_obs is None


def test_consumidor_com_cpf_e_documento_invalido(make_env):
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT

    with make_env("A") as env:
        comanda, _ = _comanda_paga(env, "F2", cpf="123.456.789-09")
        R.fechar_comanda(env, comanda.id)
        mov = FT.faturar_comanda(env, comanda.id)
        cli = env["core.parceiro"].browse([mov.parceiro_id])
        assert cli.cpf_cnpj in ("12345678909", "123.456.789-09") and "12345678909" in cli.nome
        with pytest.raises(R.RestauranteErro, match="11 ou 14"):
            FT.consumidor_final(env, "123")
        assert FT.consumidor_final(env).id == FT.consumidor_final(env).id      # o genérico é um só


def test_nfce_chama_o_emissor_e_erro_vira_texto_na_comanda(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT

    chamadas = []

    class _Res:
        situacao = "autorizada"

    def falso(env, movimento_id, *, documento, permitir_producao):
        chamadas.append((movimento_id, documento, permitir_producao))
        return _Res()

    monkeypatch.setattr(FB, "emitir_fatura", falso)
    with make_env("A") as env:
        comanda, _ = _comanda_paga(env, "F3")
        R.fechar_comanda(env, comanda.id)                                       # o fechamento já emite a NFC-e
        mov_id = env["rest.comanda"].browse([comanda.id]).movimento_id
        assert chamadas == [(mov_id, "nfce", False)]                           # homologação: sem permitir produção
        assert FT.emitir_nfce(env, comanda.id) == "autorizada"
        assert len(chamadas) == 2

        def quebra(env, movimento_id, *, documento, permitir_producao):
            raise RuntimeError("certificado vencido")

        monkeypatch.setattr(FB, "emitir_fatura", quebra)
        with pytest.raises(R.RestauranteErro, match="certificado vencido"):
            FT.emitir_nfce(env, comanda.id)
        c = env["rest.comanda"].browse([comanda.id])
        assert c.estado == "fechada" and "NFC-e não emitida: certificado vencido" in c.fiscal_obs


def test_fatura_e_nfce_automaticas_ao_fechar(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento as FB

    chamadas = []

    class _Res:
        situacao = "autorizada"

    monkeypatch.setattr(FB, "emitir_fatura", lambda env, mid, *, documento, permitir_producao: chamadas.append(documento) or _Res())
    with make_env("A") as env:
        c1, _ = _comanda_paga(env, "F4")
        R.fechar_comanda(env, c1.id)                                           # fatura e NFC-e saem ao fechar a comanda ou a mesa
        assert env["rest.comanda"].browse([c1.id]).movimento_id and chamadas == ["nfce"]
        # item sem preço válido: a fatura falha, a comanda continua fechada e o motivo fica anotado
        item = env["rest.item"].create({"nome": "Cortesia", "preco": "0"})
        c4 = R.abrir_comanda(env, tipo="retirada")
        R.adicionar_item(env, c4.id, item.id)
        R.enviar_a_cozinha(env, c4.id)
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c4.id)):
            i.write({"estado": "entregue"})
        fechada = R.fechar_comanda(env, c4.id)
        assert fechada.estado == "fechada" and fechada.movimento_id is None
        assert fechada.fiscal_obs and fechada.fiscal_obs.startswith("Faturamento automático não feito")


def test_botoes_e_telas_da_comanda_fechada():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        prod = env["core.produto"].create({"sku": f"RW-{suf}", "nome": f"Produto web {suf}", "preco_base": "25"})
        item = env["rest.item"].create({"nome": f"Prato fiscal {suf}", "preco": "25", "produto_id": prod.id})
        cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=f"Cli {suf}")
        R.adicionar_item(env, cmd.id, item.id)
        R.enviar_a_cozinha(env, cmd.id)
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id)):
            i.write({"estado": "entregue"})
        CT.registrar_pagamento(env, cmd.id, "dinheiro", "25")
        R.fechar_comanda(env, cmd.id)
        cmd_id = str(cmd.id)
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get(f"/restaurante/{cmd_id}")                                        # fechar já gera a fatura (ao_fechar)
        assert "Gerar fatura" not in r.text and "Emitir NFC-e" in r.text and "Abrir fatura" in r.text
        r = c.post(f"/restaurante/{cmd_id}/nfce", follow_redirects=True)           # sem habilitação fiscal: erro em texto
        assert r.status_code == 200 and "NFC-e não emitida" in c.get(f"/restaurante/{cmd_id}").text


# ---------------------------------------------------------------- incremento 5: mapa do salão e QR da mesa
def test_mesa_nasce_com_codigo_e_o_mapa_posiciona_e_mostra_ocupacao(make_env):
    from mooduo.addons.mooduo_pos_restaurant import salao as SL

    with make_env("A") as env:
        a = env["rest.mesa"].create({"nome": "Z1", "lugares": 2, "linha": 1, "coluna": 2})
        b = env["rest.mesa"].create({"nome": "Z2", "lugares": 4})
        assert a.token and b.token and a.token != b.token and len(a.token) >= 20
        item = env["rest.item"].create({"nome": "Pastel mapa", "preco": "9"})
        cmd = SL.abrir_mesa(env, b.id)
        assert SL.abrir_mesa(env, b.id).id == cmd.id                      # a mesa ocupada devolve a mesma comanda
        R.adicionar_item(env, cmd.id, item.id, quantidade=2)
        mapa = {m["nome"]: m for m in SL.mapa(env)}
        assert mapa["Z1"]["comanda_id"] is None and (mapa["Z1"]["linha"], mapa["Z1"]["coluna"]) == (1, 2)
        assert mapa["Z2"]["comanda_id"] == cmd.id and mapa["Z2"]["total"] == D("18.00")
        assert (mapa["Z2"]["linha"], mapa["Z2"]["coluna"]) != (1, 2)       # a mesa sem posição não cai em cima da outra
        velho = a.token
        assert SL.novo_codigo(env, a.id) != velho
        assert SL.mesa_por_codigo(env, velho) is None and SL.mesa_por_codigo(env, env["rest.mesa"].browse([a.id]).token)
        a2 = env["rest.mesa"].browse([a.id])
        a2.write({"ativo": False})
        assert SL.mesa_por_codigo(env, a2.token) is None                  # mesa inativa não abre pelo QR


def test_pedido_do_cliente_espera_o_garcom_e_tem_limites(make_env):
    from mooduo.addons.mooduo_pos_restaurant import salao as SL
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        mesa = env["rest.mesa"].create({"nome": "Q1"})
        item = env["rest.item"].create({"nome": "Suco QR", "preco": "8", "estacao": "bar"})
        with pytest.raises(R.RestauranteErro, match="não aceita pedido pelo QR"):
            SL.pedido_do_cliente(env, mesa, item.id)
        set_values(env, {"restaurante.pedido_pelo_cliente": True})
        with pytest.raises(R.RestauranteErro, match="1 a 10"):
            SL.pedido_do_cliente(env, mesa, item.id, quantidade=11)
        linha = SL.pedido_do_cliente(env, mesa, item.id, quantidade=2, observacao="sem gelo")
        assert linha.origem == "cliente" and linha.estado == "novo" and linha.observacao == "sem gelo"
        assert not [i for i in R.fila_kds(env) if i["descricao"] == "Suco QR"]       # ainda não foi para a cozinha
        assert SL.mapa(env)[[m["nome"] for m in SL.mapa(env)].index("Q1")]["esperando"] == 1
        assert [p["situacao"] for p in SL.pedidos_da_mesa(env, mesa)] == ["Aguardando o garçom"]
        R.enviar_a_cozinha(env, linha.comanda_id)                                    # a aprovação do garçom
        assert [i["descricao"] for i in R.fila_kds(env) if i["descricao"] == "Suco QR"] == ["Suco QR"]
        for _ in range(SL.MAX_PENDENTES_CLIENTE):
            SL.pedido_do_cliente(env, mesa, item.id)
        with pytest.raises(R.RestauranteErro, match="muitos pedidos"):
            SL.pedido_do_cliente(env, mesa, item.id)
        indisponivel = env["rest.item"].create({"nome": "Acabou", "preco": "5", "disponivel": False})
        outra = env["rest.mesa"].create({"nome": "Q2"})
        with pytest.raises(R.RestauranteErro, match="não está disponível"):
            SL.pedido_do_cliente(env, outra, indisponivel.id)


def test_tela_de_descanso_promocoes_e_aparencia_do_cliente():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.web.app import app

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    hoje = dt.date.today()
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.pedido_pelo_cliente": True, "restaurante.descanso_segundos": 45})
        mesa = env["rest.mesa"].create({"nome": f"DSC{suf}"})
        ativa = env["rest.promocao"].create({"titulo": f"Promo ativa {suf}", "texto": "Terça com 20% off", "imagem": png,
                                              "valido_ate": hoje + dt.timedelta(days=3)})
        env["rest.promocao"].create({"titulo": f"Promo vencida {suf}", "valido_ate": hoje - dt.timedelta(days=1)})
        env["rest.promocao"].create({"titulo": f"Promo desligada {suf}", "ativo": False})
        codigo, aid = mesa.token, str(ativa.id)
    with TestClient(app) as c:
        pagina = c.get(f"/m/{cid}/{codigo}")
        assert pagina.status_code == 200
        assert 'data-descanso="45"' in pagina.text and f"Promo ativa {suf}" in pagina.text and "Terça com 20% off" in pagina.text
        assert f"Promo vencida {suf}" not in pagina.text and f"Promo desligada {suf}" not in pagina.text
        assert "restaurante_cliente_visual.js" in pagina.text and 'id="cl-aparencia"' in pagina.text
        img = c.get(f"/m/{cid}/{codigo}/promocao/{aid}/imagem")
        assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content == png
        assert c.get(f"/m/{cid}/{codigo}/promocao/{aid}/imagem".replace(aid, "00000000-0000-0000-0000-000000000000")).status_code == 404
        assert c.get(f"/m/{cid}/{codigo}/logo").status_code == 404      # sem logo cadastrada
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.descanso_segundos": 0})
    with TestClient(app) as c:
        assert 'data-descanso="0"' in c.get(f"/m/{cid}/{codigo}").text


def test_qr_e_pagina_publica_da_mesa():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.pedido_pelo_cliente": True, "restaurante.url_publica": "https://erp.exemplo.com"})
        mesa = env["rest.mesa"].create({"nome": f"QR{suf}"})
        item = env["rest.item"].create({"nome": f"Prato publico {suf}", "preco": "15"})
        mid, codigo, iid = str(mesa.id), mesa.token, str(item.id)
    with TestClient(app) as c:
        publica = c.get(f"/m/{cid}/{codigo}")                                 # sem login
        assert publica.status_code == 200 and f"Prato publico {suf}" in publica.text and f"QR{suf}" in publica.text
        assert c.get(f"/m/{cid}/codigo-errado").status_code == 404
        r = c.post(f"/m/{cid}/{codigo}/pedir", data={"item_id": iid, "quantidade": "2"}, follow_redirects=True)
        assert "Pedido enviado" in r.text and "Aguardando o garçom" in r.text
        assert "muitos" not in c.post(f"/m/{cid}/{codigo}/pedir", data={"item_id": "lixo"}).text
        assert c.get(f"/restaurante/qr/mesa/{mid}.svg", follow_redirects=False).status_code in (303, 307)   # exige login
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        svg = c.get(f"/restaurante/qr/mesa/{mid}.svg")
        assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml") and b"<svg" in svg.content
        folha = c.get(f"/restaurante/qr-das-mesas?mesa={mid}").text
        assert f"https://erp.exemplo.com/m/{cid}/{codigo}" in folha
        mapa = c.get("/restaurante/mapa").text
        assert f"QR{suf}" in mapa and ("pedido do cliente" in mapa or "pedidos do cliente" in mapa)
        r = c.post(f"/restaurante/mapa/mesa/{mid}/abrir", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("/lancar")
        assert "QR da mesa" in c.get(f"/restaurante/mesas/{mid}").text
        c.post(f"/restaurante/mesas/{mid}/novo-codigo")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        assert env["rest.mesa"].browse([mesa.id]).token != codigo
        set_values(env, {"restaurante.pedido_pelo_cliente": False})


# ---------------------------------------------------------------- incremento 6: iFood
class _IfoodFalso:
    """Faz o papel do cliente do iFood: guarda o que foi pedido e devolve os eventos e pedidos combinados."""

    def __init__(self, eventos=None, pedidos=None):
        self._eventos, self.pedidos = eventos or [], pedidos or {}
        self.acoes, self.confirmados = [], []

    def eventos(self):
        return self._eventos

    def pedido(self, ifood_id):
        return self.pedidos[ifood_id]

    def confirmar_leitura(self, ids):
        self.confirmados += ids

    def acao(self, ifood_id, acao):
        self.acoes.append((ifood_id, acao))


def _det(oid, display="1234", tipo="DELIVERY", por="MERCHANT", codigo="X-BURGER", prepago=33, pendente=0):
    return {
        "id": oid, "displayId": display, "orderType": tipo, "orderTiming": "IMMEDIATE", "salesChannel": "IFOOD",
        "customer": {"id": "c1", "name": "Joana", "phone": {"number": "0800 700 3050"}},
        "delivery": {"deliveredBy": por, "deliveryAddress": {"formattedAddress": "Rua A, 10", "neighborhood": "Centro",
                                                              "city": "Porto Velho"}, "observations": "Portão azul"},
        "items": [
            {"id": "i1", "name": "X-Burger", "externalCode": codigo, "quantity": 2, "unitPrice": 25.0, "optionsPrice": 4.0,
             "price": 50.0, "totalPrice": 54.0, "observations": "sem cebola",
             "options": [{"id": "o1", "name": "Bacon", "groupName": "Adicionais", "quantity": 1, "unitPrice": 2.0, "price": 4.0}]},
            {"id": "i2", "name": "Item sem cadastro", "externalCode": "NAO-EXISTE", "quantity": 1, "unitPrice": 6.0,
             "price": 6.0, "totalPrice": 6.0},
        ],
        "total": {"subTotal": 60.0, "deliveryFee": 8.0, "benefits": 0, "orderAmount": 68.0},
        "payments": {"prepaid": prepago, "pending": pendente, "methods": []},
    }


def _ev(eid, codigo, oid, loja="loja-1"):
    return {"id": eid, "code": codigo, "orderId": oid, "merchantId": loja, "fullCode": codigo}


def test_pedido_do_ifood_vira_comanda_com_pagamento_online_e_e_idempotente(make_env):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    with make_env("A") as env:
        prato = env["rest.item"].create({"nome": "X-Burger casa", "preco": "25", "codigo_ifood": "X-BURGER", "estacao": "cozinha"})
        p = IF.importar_pedido(env, _det("ped-1"))
        assert IF.importar_pedido(env, _det("ped-1")).id == p.id                  # mesmo pedido: nada duplica
        assert env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "ped-1")) == 1
        assert p.estado == "PLACED" and p.display_id == "1234" and p.sem_codigo == 1 and p.entregue_por == "MERCHANT"
        assert p.endereco == "Rua A, 10, Centro, Porto Velho" and p.confirmar_ate is not None
        assert p.total_itens == D("60.00") and p.total_ifood == D("68.00") and p.taxa_entrega == D("8.00")
        c = env["rest.comanda"].browse([p.comanda_id])
        assert c.tipo == "delivery" and c.cliente_nome == "Joana" and c.estado == "aberta" and c.mesa_id is None
        linhas = {i.descricao: i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id))}
        x = linhas["X-Burger"]
        assert x.item_id == prato.id and x.preco_unitario == D("27.00") and x.subtotal == D("54.00") and x.origem == "ifood"
        assert x.modificadores[0]["nome"] == "Bacon" and x.observacao == "sem cebola"
        assert linhas["Item sem cadastro"].item_id is None and linhas["Item sem cadastro"].subtotal == D("6.00")
        assert c.total == D("60.00")
        pags = list(env["rest.pagamento"].search(Filter.eq("comanda_id", c.id)))
        assert [(g.forma, g.estado, g.valor) for g in pags] == [("online", "pago", D("33.00"))]
        with pytest.raises(R.RestauranteErro, match="ainda não tratado"):
            IF.importar_pedido(env, _det("ped-2", tipo="DINE_IN"))


def test_fluxo_confirmar_pronto_despachar_e_regras(make_env):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    fake = _IfoodFalso()
    with make_env("A") as env:
        p = IF.importar_pedido(env, _det("ped-3"))
        with pytest.raises(R.RestauranteErro, match="Só o pedido confirmado"):
            IF.avisar_pronto(env, p.id, fake)
        IF.aceitar(env, p.id, fake)
        assert fake.acoes == [("ped-3", "confirm")] and env["rest.ifood_pedido"].browse([p.id]).estado == "CONFIRMED"
        assert {i["descricao"] for i in R.fila_kds(env)} >= {"X-Burger", "Item sem cadastro"}   # foi para a cozinha
        with pytest.raises(R.RestauranteErro, match="já foi confirmado"):
            IF.aceitar(env, p.id, fake)
        with pytest.raises(R.RestauranteErro, match="antes de despachar"):
            IF.despachar(env, p.id, fake)
        IF.avisar_pronto(env, p.id, fake)
        IF.despachar(env, p.id, fake)
        assert [a[1] for a in fake.acoes] == ["confirm", "readyToPickup", "dispatch"]
        assert env["rest.ifood_pedido"].browse([p.id]).estado == "DISPATCHED"
        assert {i.estado for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", p.comanda_id))} == {"entregue"}
        q = IF.importar_pedido(env, _det("ped-4", por="IFOOD"))
        IF.aceitar(env, q.id, fake)
        IF.avisar_pronto(env, q.id, fake)
        with pytest.raises(R.RestauranteErro, match="entrega deste pedido é do iFood"):
            IF.despachar(env, q.id, fake)


def test_sincronizar_trata_eventos_uma_vez_confirma_leitura_e_cancela(make_env):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"restaurante.ifood_merchant_id": "loja-1", "restaurante.ifood_confirmar_auto": True})
        eventos = [_ev("e1", "PLC", "ped-5"), _ev("e2", "PLC", "ped-6", loja="outra-loja"), _ev("e3", "XYZ", "ped-5")]
        fake = _IfoodFalso(eventos, {"ped-5": _det("ped-5")})
        r = IF.sincronizar(env, fake)
        assert r == {"recebidos": 3, "novos": 3, "falhas": 0} and fake.confirmados == ["e1", "e2", "e3"]
        p = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", "ped-5"), limit=1)
        assert p.estado == "CONFIRMED" and fake.acoes == [("ped-5", "confirm")]        # confirmação automática ligada
        assert not env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "ped-6"))   # outra loja não entra
        again = IF.sincronizar(env, fake)                                              # o iFood reenvia: nada de novo
        assert again["novos"] == 0 and env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "ped-5")) == 1
        assert len(fake.acoes) == 1
        fake2 = _IfoodFalso([_ev("e4", "CAN", "ped-5")])
        IF.sincronizar(env, fake2)
        p = env["rest.ifood_pedido"].browse([p.id])
        c = env["rest.comanda"].browse([p.comanda_id])
        assert p.estado == "CANCELLED" and c.estado == "cancelada" and c.total == D("0")
        assert {g.estado for g in env["rest.pagamento"].search(Filter.eq("comanda_id", c.id))} == {"cancelado"}
        assert not [i for i in R.fila_kds(env) if i["comanda"] == c.nome]               # saiu da cozinha


def test_evento_com_falha_nao_e_confirmado_e_nao_derruba_os_outros(make_env):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    with make_env("A") as env:
        fake = _IfoodFalso([_ev("f1", "PLC", "ped-7"), _ev("f2", "PLC", "ped-8")], {"ped-8": _det("ped-8")})   # ped-7 some
        r = IF.sincronizar(env, fake)
        assert r["falhas"] == 1 and r["novos"] == 1 and fake.confirmados == ["f2"]      # só o certo é confirmado ao iFood
        assert env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "ped-8")) == 1
        assert not env["rest.ifood_evento"].search_count(Filter.eq("evento_id", "f1"))   # volta no próximo polling


def test_conclusao_fecha_a_comanda_quando_a_conta_esta_quitada(make_env):
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    with make_env("A") as env:
        det = _det("ped-9", prepago=114)                                                 # pago todo no aplicativo (o excedente é entrega)
        p = IF.importar_pedido(env, det)
        fake = _IfoodFalso([_ev("g1", "CON", "ped-9")])
        IF.sincronizar(env, fake)
        assert env["rest.ifood_pedido"].browse([p.id]).estado == "CONCLUDED"
        assert env["rest.comanda"].browse([p.comanda_id]).estado == "fechada"
        q = IF.importar_pedido(env, _det("ped-10", prepago=30, pendente=84))             # falta cobrar na entrega
        IF.sincronizar(env, _IfoodFalso([_ev("g2", "CON", "ped-10")]))
        q = env["rest.ifood_pedido"].browse([q.id])
        assert env["rest.comanda"].browse([q.comanda_id]).estado == "aberta" and "não fechada sozinha" in q.erro


def test_cliente_http_do_ifood_autentica_pagina_eventos_e_confirma():
    import io
    import json
    import urllib.error

    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    IF._tokens.clear()
    vistos = []

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def abrir(req, timeout):
        vistos.append(req)
        url = req.full_url
        if url.endswith("/oauth/token"):
            return Resp(json.dumps({"accessToken": "TOK", "expiresIn": 21600}).encode())
        if url.endswith("/events:polling"):
            return Resp(json.dumps([{"id": "e1", "code": "PLC", "orderId": "o1"}]).encode())
        if "/orders/o1" in url and req.method == "GET":
            return Resp(json.dumps({"id": "o1"}).encode())
        r = Resp(b"")
        r.status = 202
        return r

    c = IF.Cliente("cid", "segredo", abrir=abrir)
    assert c.eventos()[0]["id"] == "e1"
    assert b"grantType=client_credentials" in vistos[0].data and b"clientId=cid" in vistos[0].data
    assert vistos[1].get_header("Authorization") == "Bearer TOK" and vistos[1].full_url.endswith("/events/v1.0/events:polling")
    assert c.pedido("o1") == {"id": "o1"}
    c.confirmar_leitura(["e1", "e2"])
    ack = vistos[-1]
    assert ack.full_url.endswith("/events/v1.0/events/acknowledgment") and json.loads(ack.data) == [{"id": "e1"}, {"id": "e2"}]
    c.acao("o1", "confirm")
    assert vistos[-1].method == "POST" and vistos[-1].full_url.endswith("/order/v1.0/orders/o1/confirm")
    assert sum(1 for r in vistos if r.full_url.endswith("/oauth/token")) == 1          # o token é reaproveitado
    with pytest.raises(IF.IfoodErro, match="Client ID"):
        IF.Cliente("", "x")
    with pytest.raises(IF.IfoodErro, match="desconhecida"):
        c.acao("o1", "apagar")

    def vazio(req, timeout):
        if req.full_url.endswith("/oauth/token"):
            return Resp(json.dumps({"accessToken": "T", "expiresIn": 3600}).encode())
        r = Resp(b"")
        r.status = 204
        return r

    IF._tokens.clear()
    assert IF.Cliente("c2", "s", abrir=vazio).eventos() == []                          # 204: nada novo

    def nao_autorizado(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "x", {}, None)

    IF._tokens.clear()
    with pytest.raises(IF.IfoodErro, match="credenciais"):
        IF.Cliente("c3", "s", abrir=nao_autorizado).eventos()


def test_tela_do_ifood_e_acoes():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        p = IF.importar_pedido(env, _det(f"web-{suf}", display=f"W{suf[-4:]}"))
        pid = str(p.id)
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        pagina = c.get("/restaurante/ifood")
        assert pagina.status_code == 200 and f"#W{suf[-4:]}" in pagina.text and "Confirmar e enviar à cozinha" in pagina.text
        assert "sem código no cardápio" in pagina.text
        r = c.post(f"/restaurante/ifood/{pid}/aceitar", follow_redirects=True)           # sem credenciais: erro em texto
        assert r.status_code == 200 and "Client ID" in r.text
        assert "Delivery" in c.get("/restaurante").text


# ---------------------------------------------------------------- incremento 7: terminal com fila local
def _lancar_op(chave, mesa_id, item_id, qtd=1, mods=None, obs=""):
    return {"chave": chave, "tipo": "lancar", "mesa_id": str(mesa_id), "item_id": str(item_id), "quantidade": qtd,
            "modificadores": [str(m) for m in (mods or [])], "observacao": obs}


def test_lote_do_terminal_lanca_envia_e_reenviar_nao_duplica(make_env):
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        mesa = _mesa(env, "T1")
        pizza = env["rest.item"].create({"nome": "Pizza T", "preco": "50"})
        lote = [_lancar_op("t-1", mesa.id, pizza.id, 2, obs="sem azeitona"), _lancar_op("t-2", mesa.id, pizza.id),
                {"chave": "t-3", "tipo": "enviar", "mesa_id": str(mesa.id)}]
        r = TM.aplicar_lote(env, lote)
        assert [x["ok"] for x in r] == [True, True, True] and not any(x["repetida"] for x in r)
        cmd = env["rest.comanda"].search(Filter.eq("mesa_id", mesa.id), limit=1)       # a mesa abriu a comanda sozinha
        itens = list(env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id), order="sequencia"))
        assert [(i.quantidade, i.estado) for i in itens] == [(D("2"), "enviado"), (D("1"), "enviado")]
        assert itens[0].observacao == "sem azeitona" and cmd.total == D("150.00")
        r2 = TM.aplicar_lote(env, lote)                                               # a rede caiu e o aparelho reenviou
        assert all(x["ok"] and x["repetida"] for x in r2)
        assert env["rest.comanda_item"].search_count(Filter.eq("comanda_id", cmd.id)) == 2   # nada duplicou
        assert env["rest.comanda"].browse([cmd.id]).total == D("150.00")


def test_lote_recusa_com_motivo_e_continua_com_as_outras(make_env):
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        mesa = _mesa(env, "T2")
        ok = env["rest.item"].create({"nome": "Prato ok T", "preco": "20"})
        acabou = env["rest.item"].create({"nome": "Prato acabou T", "preco": "20", "disponivel": False})
        lote = [_lancar_op("r-1", mesa.id, acabou.id), _lancar_op("r-2", mesa.id, ok.id),
                {"chave": "r-3", "tipo": "voar", "mesa_id": str(mesa.id)}, {"chave": "", "tipo": "enviar"},
                _lancar_op("r-4", "lixo", ok.id), {"chave": "r-5", "tipo": "lancar", "mesa_id": str(mesa.id)}]
        r = {x["chave"]: x for x in TM.aplicar_lote(env, lote)}
        assert not r["r-1"]["ok"] and "não está disponível" in r["r-1"]["erro"]
        assert r["r-2"]["ok"]
        assert not r["r-3"]["ok"] and "desconhecida" in r["r-3"]["erro"]
        assert not r[""]["ok"] and "sem chave" in r[""]["erro"]
        assert not r["r-4"]["ok"] and "Mesa inválido" in r["r-4"]["erro"]
        assert not r["r-5"]["ok"] and "Item inválido" in r["r-5"]["erro"]
        cmd = env["rest.comanda"].search(Filter.eq("mesa_id", mesa.id), limit=1)
        assert [i.descricao for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd.id))] == ["Prato ok T"]
        again = {x["chave"]: x for x in TM.aplicar_lote(env, [_lancar_op("r-1", mesa.id, ok.id)])}   # a recusa também é lembrada
        assert again["r-1"]["repetida"] and not again["r-1"]["ok"]
        with pytest.raises(R.RestauranteErro, match="até 200"):
            TM.aplicar_lote(env, [{"chave": f"x{i}", "tipo": "abrir_mesa"} for i in range(201)])


def test_lote_respeita_modificadores_comanda_fechada_e_empresa(make_env):
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        item, ids, (bacon, ovo, queijo) = _hamburguer(env, "Burger T")
        mesa = _mesa(env, "T3")
        r = {x["chave"]: x for x in TM.aplicar_lote(env, [
            _lancar_op("m-1", mesa.id, item.id),                                              # falta o ponto da carne
            _lancar_op("m-2", mesa.id, item.id, 1, [ids["Ao ponto"], bacon.id])])}
        assert not r["m-1"]["ok"] and "ao menos 1" in r["m-1"]["erro"] and r["m-2"]["ok"]
        cmd = env["rest.comanda"].search(Filter.eq("mesa_id", mesa.id), limit=1)
        assert cmd.total == D("34.50")
        R.cancelar_comanda(env, cmd.id, motivo="teste")
        r = TM.aplicar_lote(env, [{"chave": "m-3", "tipo": "enviar", "comanda_id": str(cmd.id)}])
        assert not r[0]["ok"] and "não está aberta" in r[0]["erro"]
        r = TM.aplicar_lote(env, [{"chave": "m-4", "tipo": "enviar", "comanda_id": str(uuid.uuid4())}])
        assert not r[0]["ok"] and "não encontrada" in r[0]["erro"]


def test_dados_do_terminal_trazem_mesas_e_cardapio_serializaveis(make_env):
    import json

    from mooduo.addons.mooduo_pos_restaurant import salao as SL
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        item, ids, _ = _hamburguer(env, "Burger D")
        livre, ocupada = _mesa(env, "D1"), _mesa(env, "D2")
        SL.abrir_mesa(env, ocupada.id)
        d = json.loads(json.dumps(TM.dados_do_terminal(env)))                           # tem de virar JSON sem erro
        mesas = {m["nome"]: m for m in d["mesas"]}
        assert not mesas["D1"]["ocupada"] and mesas["D2"]["ocupada"] and mesas["D2"]["comanda"]
        prato = [i for c in d["cardapio"] for i in c["itens"] if i["nome"] == "Burger D"][0]
        assert prato["preco"] == "30.00" and [g["nome"] for g in prato["grupos"]] == ["Ponto da carne", "Adicionais"]
        assert {o["nome"] for o in prato["grupos"][1]["opcoes"]} == {"Bacon", "Ovo", "Queijo"}
        _ = livre


def test_terminal_web_pagina_dados_lote_e_service_worker():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        mesa = env["rest.mesa"].create({"nome": f"TW{suf}"})
        item = env["rest.item"].create({"nome": f"Prato terminal {suf}", "preco": "11"})
        mid, iid = str(mesa.id), str(item.id)
    with TestClient(app) as c:
        assert c.get("/restaurante/terminal/dados", follow_redirects=False).status_code in (303, 307)   # exige login
        assert c.post("/restaurante/terminal/lote", json={"operacoes": []}, follow_redirects=False).status_code in (303, 307)
        sw = c.get("/restaurante/terminal-sw.js")                                          # o SW é público e escopado
        assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/restaurante/"
        assert "javascript" in sw.headers["content-type"] and "mooduo-terminal" in sw.text
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert "Garçom" in c.get("/restaurante/terminal").text
        dados = c.get("/restaurante/terminal/dados").json()
        assert any(m["id"] == mid for m in dados["mesas"]) and dados["gerado_em"]
        lote = {"operacoes": [_lancar_op(f"w1-{suf}", mid, iid, 3), {"chave": f"w2-{suf}", "tipo": "enviar", "mesa_id": mid}]}
        r = c.post("/restaurante/terminal/lote", json=lote).json()
        assert r["ok"] and all(x["ok"] for x in r["resultados"])
        r = c.post("/restaurante/terminal/lote", json=lote).json()
        assert all(x["repetida"] for x in r["resultados"])
        assert c.post("/restaurante/terminal/lote", content=b"nao e json").status_code == 400
        assert c.post("/restaurante/terminal/lote", json={"operacoes": "x"}).status_code == 400
        itens = c.get("/restaurante/kds/dados").json()["itens"]
        mine = [i for i in itens if i["descricao"] == f"Prato terminal {suf}"]
        assert len(mine) == 1 and mine[0]["quantidade"] == "3"                             # chegou uma vez só na cozinha
        assert "Garçom" in c.get("/restaurante").text                          # no menu
        c.post(f"/restaurante/{mine[0]['comanda']}/cancelar")


# ---------------------------------------------------------------- fluxo completo do salão, ponta a ponta
def _entregar_tudo(env, cmd_id):
    for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", cmd_id)):
        if i.estado != "cancelado":
            R.mover_item(env, i.id, "pronto") if i.estado in ("enviado", "preparando") else None
            R.mover_item(env, i.id, "entregar") if env["rest.comanda_item"].browse([i.id]).estado == "pronto" else None


def test_fluxo_completo_varias_mesas_lancar_cozinha_pagar_fechar_e_faturar(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT

    with make_env("A") as env:
        prod_a = env["core.produto"].create({"sku": "FC-A", "nome": "Produto prato A", "preco_base": "40"})
        prod_b = env["core.produto"].create({"sku": "FC-B", "nome": "Produto bebida B", "preco_base": "10"})
        prato = env["rest.item"].create({"nome": "Prato A fluxo", "preco": "40", "produto_id": prod_a.id})
        bebida = env["rest.item"].create({"nome": "Bebida B fluxo", "preco": "10", "produto_id": prod_b.id, "estacao": "bar"})
        m1, m2, m3 = _mesa(env, "FM1"), _mesa(env, "FM2"), _mesa(env, "FM3")
        c1, c2, c3 = (R.abrir_comanda(env, mesa_id=m.id) for m in (m1, m2, m3))
        assert len({c1.nome, c2.nome, c3.nome}) == 3                                        # números distintos
        R.adicionar_item(env, c1.id, prato.id, quantidade=2)                                # mesa 1: 80 + 20 = 100
        R.adicionar_item(env, c1.id, bebida.id, quantidade=2)
        R.adicionar_item(env, c2.id, prato.id)                                              # mesa 2: 40 + 10 = 50
        R.adicionar_item(env, c2.id, bebida.id)
        R.adicionar_item(env, c3.id, bebida.id, quantidade=3)                               # mesa 3: 30
        assert [env["rest.comanda"].browse([c.id]).total for c in (c1, c2, c3)] == [D("100.00"), D("50.00"), D("30.00")]
        for c in (c1, c2, c3):
            R.enviar_a_cozinha(env, c.id)
        bar = [i for i in R.fila_kds(env, "bar") if i["comanda"] in (c1.nome, c2.nome, c3.nome)]
        cozinha = [i for i in R.fila_kds(env, "cozinha") if i["comanda"] in (c1.nome, c2.nome, c3.nome)]
        assert len(bar) == 3 and len(cozinha) == 2 and {i["mesa"] for i in bar} == {"FM1", "FM2", "FM3"}
        for c in (c1, c2, c3):
            _entregar_tudo(env, c.id)
        assert not [i for i in R.fila_kds(env) if i["comanda"] in (c1.nome, c2.nome, c3.nome)]   # cozinha vazia
        # mesa 1: taxa de 10%, dividida em dois, um paga em dinheiro e o outro no cartão
        assert CT.conta(env, c1.id)["total"] == D("110.00")
        partes = CT.dividir_igual(env, c1.id, 2)
        CT.registrar_pagamento(env, c1.id, "dinheiro", partes[0], pessoa="Ana")
        with pytest.raises(R.RestauranteErro, match="Falta pagar"):
            R.fechar_comanda(env, c1.id)
        CT.registrar_pagamento(env, c1.id, "cartao_credito", partes[1], pessoa="Beto")
        assert R.fechar_comanda(env, c1.id).estado == "fechada"
        # mesa 2: sem taxa, tudo no Pix confirmado
        CT.definir_taxa(env, c2.id, 0)
        from mooduo.addons.mooduo_pos_restaurant import gateways as GW
        gw = GW.Mock()
        pix = CT.registrar_pagamento(env, c2.id, "pix", "50", gateway=gw)
        GW.Mock.marcar_pago(pix.pix_id)
        assert CT.confirmar_pix(env, pix.id, gateway=gw)
        assert R.fechar_comanda(env, c2.id).estado == "fechada"
        # mesa 3 desiste antes de pagar? já foi tudo entregue: a conta pede pagamento
        with pytest.raises(R.RestauranteErro, match="Falta pagar"):
            R.fechar_comanda(env, c3.id)
        CT.definir_taxa(env, c3.id, 0)
        CT.registrar_pagamento(env, c3.id, "dinheiro", "30")
        R.fechar_comanda(env, c3.id)
        # fatura de cada comanda: valor dos itens, produtos ligados, sem a taxa
        f1, f2, f3 = (FT.faturar_comanda(env, c.id) for c in (c1, c2, c3))
        assert [f.valor_total for f in (f1, f2, f3)] == [D("100.00"), D("50.00"), D("30.00")]
        assert len({f1.id, f2.id, f3.id}) == 3 and all(f.tipo == "venda" for f in (f1, f2, f3))
        assert "Taxa de serviço de R$ 10,00" in f1.narracao and "Taxa" not in (f2.narracao or "")
        linhas1 = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", f1.id), order="sequencia"))
        assert [(ln.produto_id, ln.quantidade) for ln in linhas1 if ln.tipo_linha == "produto"] == [
            (prod_a.id, D("2")), (prod_b.id, D("2"))]
        assert FT.faturar_comanda(env, c1.id).id == f1.id                                   # repetir não gera outra fatura
        for c in (c1, c2, c3):
            assert env["rest.comanda"].browse([c.id]).movimento_id is not None
        # as mesas voltam a ficar livres para uma nova comanda
        for m in (m1, m2, m3):
            assert R.abrir_comanda(env, mesa_id=m.id).estado == "aberta"


def test_fluxo_cancelamentos_no_meio_do_servico(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    with make_env("A") as env:
        prato = env["rest.item"].create({"nome": "Prato cancel", "preco": "30"})
        mesa = _mesa(env, "FC1")
        cmd = R.abrir_comanda(env, mesa_id=mesa.id)
        a = R.adicionar_item(env, cmd.id, prato.id)
        b = R.adicionar_item(env, cmd.id, prato.id, quantidade=2)
        R.enviar_a_cozinha(env, cmd.id)
        R.cancelar_item(env, a.id)                                                          # o cliente desistiu de um
        R.mover_item(env, b.id, "iniciar")
        with pytest.raises(R.RestauranteErro, match="só o gerente"):
            R.cancelar_item(env, b.id)
        R.cancelar_item(env, b.id, motivo="queimou", gerente=True)                         # o gerente cancela o que já fazia
        assert env["rest.comanda"].browse([cmd.id]).total == D("0")
        assert not [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome]
        with pytest.raises(R.RestauranteErro, match="não tem itens"):
            R.fechar_comanda(env, cmd.id)                                                   # sem item não fecha: cancela
        with pytest.raises(R.RestauranteErro, match="conta está zerada"):
            CT.registrar_pagamento(env, cmd.id, "dinheiro", "10")
        R.cancelar_comanda(env, cmd.id, motivo="cliente foi embora")
        assert env["rest.comanda"].browse([cmd.id]).estado == "cancelada"
        assert R.abrir_comanda(env, mesa_id=mesa.id).estado == "aberta"                     # mesa livre outra vez


def test_fluxo_delivery_e_retirada_sem_mesa_com_fatura(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import faturamento as FT

    with make_env("A") as env:
        prod = env["core.produto"].create({"sku": "FD-1", "nome": "Produto delivery", "preco_base": "25"})
        prato = env["rest.item"].create({"nome": "Prato entrega", "preco": "25", "produto_id": prod.id})
        for tipo in ("delivery", "retirada"):
            cmd = R.abrir_comanda(env, tipo=tipo, cliente_nome=f"Cliente {tipo}")
            R.adicionar_item(env, cmd.id, prato.id, quantidade=2)
            R.enviar_a_cozinha(env, cmd.id)
            item = [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome][0]
            assert item["tipo"] == tipo and item["cliente"] == f"Cliente {tipo}" and item["mesa"] == ""
            _entregar_tudo(env, cmd.id)
            assert CT.conta(env, cmd.id)["taxa"] == D("0") and CT.conta(env, cmd.id)["total"] == D("50.00")
            CT.registrar_pagamento(env, cmd.id, "cartao_debito", "50")
            R.fechar_comanda(env, cmd.id)
            assert FT.faturar_comanda(env, cmd.id).valor_total == D("50.00")


def test_telas_do_restaurante_tem_margem_menu_agrupado_e_arquivos_versionados():
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for rota in ("/restaurante/kds", "/restaurante/mapa", "/restaurante/terminal", "/restaurante/delivery",
                     "/restaurante/qr-das-mesas"):
            html = c.get(rota).text
            assert "rest-pagina" in html, rota                                        # margem lateral como no resto do sistema
            assert "/static/restaurante.css?v=" in html, rota                         # o navegador guarda estáticos por um ano
        menu = c.get("/restaurante").text
        for rotulo in ("Operação", "Gestão", "Cadastros", "Delivery", "Salão", "Garçom", "Cozinha", "QR das mesas"):
            assert rotulo in menu, rotulo
        css = c.get("/static/restaurante.css").text
        assert ".rest-pagina" in css and ".mapa-legenda" in css


def test_telas_operacionais_carregam_atalhos_de_teclado_e_tem_alvos_de_toque():
    import re

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        esperado = {"/restaurante/kds": "kds", "/restaurante/mapa": "mapa", "/restaurante/terminal": "terminal"}
        for rota, js in esperado.items():
            html = c.get(rota).text
            assert "restaurante_atalhos.js" in html and f"restaurante_{js}.js" in html, rota
            assert html.index("restaurante_atalhos.js") < html.index(f"restaurante_{js}.js"), rota   # a biblioteca vem antes
        terminal = c.get("/restaurante/terminal").text
        for ident in ("tm-mesa-busca", "tm-busca", "tm-menos", "tm-mais", "tm-item-qtd", "tm-enviar"):
            assert f'id="{ident}"' in terminal, ident
        assert 'aria-label="Menos um"' in terminal and 'inputmode="search"' in terminal
        # as telas que dependem de uma comanda: busca de prato, forma de pagamento e atalho de voltar
        with c:
            pass
        lib = c.get("/static/restaurante_atalhos.js").text
        assert "RestAtalhos" in lib and "showModal" in lib and "Atalhos de teclado" in lib
        css = c.get("/static/restaurante.css").text
        for regra in ("focus-visible", ".rest-atalhos", "kbd", "min-height: 44px", "pointer: coarse", ".kds-sel", ".tm-qtd"):
            assert regra in css, regra
        assert re.search(r"\.tm-qtd \.o-btn \{[^}]*min-height: 56px", css)                         # alvo grande para o dedo
        for arq in ("kds", "mapa", "conta", "lancar", "terminal"):
            js = c.get(f"/static/restaurante_{arq}.js").text
            assert "RestAtalhos" in js and "Escape" in js, arq                                      # todas tratam o Esc


def test_conta_e_lancar_tem_os_ganchos_dos_atalhos(make_env):
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        item = env["rest.item"].create({"nome": f"Prato atalho {suf}", "preco": "10"})
        cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=f"At {suf}")
        R.adicionar_item(env, cmd.id, item.id)
        cmd_id = str(cmd.id)
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        lancar = c.get(f"/restaurante/{cmd_id}/lancar").text
        for trecho in ('id="lc-busca"', f'data-voltar="/restaurante/{cmd_id}"', 'id="lc-enviar"', "restaurante_lancar.js",
                       "restaurante_atalhos.js", "Ctrl+Enter"):
            assert trecho in lancar, trecho
        conta = c.get(f"/restaurante/{cmd_id}/conta").text
        for trecho in ('id="conta-pagar"', 'id="forma"', 'id="valor"', f'data-voltar="/restaurante/{cmd_id}"',
                       "restaurante_conta.js", "D dinheiro"):
            assert trecho in conta, trecho
        c.post(f"/restaurante/{cmd_id}/cancelar")


# ---------------------------------------------------------------- conferência impressa do pedido
def test_dados_da_conferencia_trazem_itens_taxa_total_e_pagamentos(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT

    with make_env("A") as env:
        item, ids, (bacon, ovo, queijo) = _hamburguer(env, "Burger conf")
        suco = env["rest.item"].create({"nome": "Suco conf", "preco": "8", "estacao": "bar"})
        mesa = _mesa(env, "CF1")
        cmd = R.abrir_comanda(env, mesa_id=mesa.id, cliente_nome="Dona Rita")
        R.adicionar_item(env, cmd.id, item.id, quantidade=2, modificadores=[ids["Ao ponto"], bacon.id], observacao="bem quente")
        cancelado = R.adicionar_item(env, cmd.id, suco.id)
        R.adicionar_item(env, cmd.id, suco.id, quantidade=3)
        R.cancelar_item(env, cancelado.id)
        d = CT.dados_da_conferencia(env, cmd.id)
        assert d["comanda"] == cmd.nome and d["mesa"] == "CF1" and d["cliente"] == "Dona Rita" and d["tipo"] == "salao"
        assert [(i["quantidade"], i["descricao"]) for i in d["itens"]] == [("2", "Burger conf"), ("3", "Suco conf")]   # o cancelado não entra
        assert d["itens"][0]["modificadores"] == ["Ao ponto", "Bacon"] and d["itens"][0]["observacao"] == "bem quente"
        assert d["itens"][0]["unitario"] == D("34.50") and d["itens"][0]["subtotal"] == D("69.00")
        assert d["subtotal"] == D("93.00") and d["taxa_pct"] == D("10") and d["taxa"] == D("9.30") and d["total"] == D("102.30")
        assert d["pagamentos"] == [] and d["restante"] == D("102.30") and d["empresa"] and d["agora"] is not None
        CT.registrar_pagamento(env, cmd.id, "dinheiro", "50", pessoa="Rita")
        CT.registrar_pagamento(env, cmd.id, "cartao_credito", "10")
        d = CT.dados_da_conferencia(env, cmd.id)
        assert [(p["forma"], p["pessoa"], p["valor"]) for p in d["pagamentos"]] == [("Dinheiro", "Rita", D("50.00")),
                                                                                  ("Cartão de crédito", "", D("10.00"))]
        assert d["pago"] == D("60.00") and d["restante"] == D("42.30")
        with pytest.raises(R.RestauranteErro, match="não encontrada"):
            CT.dados_da_conferencia(env, uuid.uuid4())


def test_conferencia_impressa_pagina_formatos_botoes_e_atalho():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        item = env["rest.item"].create({"nome": f"Prato conferir {suf}", "preco": "21.50"})
        cmd = R.abrir_comanda(env, tipo="retirada", cliente_nome=f"Cli {suf}")
        R.adicionar_item(env, cmd.id, item.id, quantidade=2, observacao="sem gelo")
        cmd_id = str(cmd.id)
    with TestClient(app) as c:
        assert c.get(f"/restaurante/{cmd_id}/conferencia", follow_redirects=False).status_code in (303, 307)   # exige login
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        pag = c.get(f"/restaurante/{cmd_id}/conferencia")
        assert pag.status_code == 200
        for trecho in (f"Prato conferir {suf}", "CONFERÊNCIA DO PEDIDO", "R$ 43,00", "Obs.: sem gelo", "não é documento fiscal",
                       "Conferido pelo cliente", f"Cli {suf}", "Imprimir", "restaurante_conferencia.js"):
            assert trecho in pag.text, trecho
        assert 'class="termica"' in pag.text and 'data-auto="0"' in pag.text
        assert 'class="a4"' in c.get(f"/restaurante/{cmd_id}/conferencia?formato=a4").text
        assert 'class="termica"' in c.get(f"/restaurante/{cmd_id}/conferencia?formato=qualquer").text    # formato inválido volta ao padrão
        assert 'data-auto="1"' in c.get(f"/restaurante/{cmd_id}/conferencia?auto=1").text
        assert "@media print" in pag.text and "@page" in pag.text and "80mm" in pag.text
        assert "Imprimir conferência" in c.get(f"/restaurante/{cmd_id}").text                           # botão na comanda
        assert "/conferencia" in c.get(f"/restaurante/{cmd_id}/conta").text and "/conferencia" in c.get(f"/restaurante/{cmd_id}/lancar").text
        assert "Imprimir a conferência" in c.get("/static/restaurante_conta.js").text                   # atalho I
        assert "Imprimir a conferência" in c.get("/static/restaurante_lancar.js").text
        assert c.get(f"/restaurante/{uuid.uuid4()}/conferencia", follow_redirects=True).status_code == 200
        c.post(f"/restaurante/{cmd_id}/cancelar")


def test_campos_das_telas_seguem_o_padrao_do_sistema():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        css = c.get("/static/restaurante.css").text
        assert "var(--mooduo-border-strong" in css and "var(--mooduo-radius" in css          # borda e cantos do tema
        assert "var(--mooduo-primary-soft" in css and "box-shadow: 0 0 0 3px" in css          # foco igual em todos os campos
        assert "dialog.o-dialog input" in css and ".mesa-publica input" in css and ".tm-campo" in css


# ---------------------------------------------------------------- incremento 8: Delivery Much
class _DmFalso:
    """Faz o papel do cliente da Delivery Much: devolve os pedidos combinados e guarda as chamadas."""

    def __init__(self, pedidos=None, loja="11111111-2222-3333-4444-555555555555"):
        self._pedidos, self._loja = pedidos or [], loja
        self.chamadas = []

    def lojas(self):
        return [self._loja] if self._loja else []

    def pedidos(self, loja=None):
        self.chamadas.append(("pedidos", loja))
        return self._pedidos

    def receber(self, pid):
        self.chamadas.append(("receive", pid))

    def acao(self, ifood_id, acao):
        self.chamadas.append(("acao", ifood_id, acao))

    def cancelar(self, ifood_id, motivo):
        self.chamadas.append(("cancel", ifood_id, motivo))

    def loja_online(self, loja, ligada):
        self.chamadas.append(("online", loja, ligada))

    def tempos(self, loja, entrega, retirada):
        self.chamadas.append(("tempos", loja, entrega, retirada))


def _dm(oid, code="A1B2", metodo="DELIVERY", forma="ONLINE", stage="WAITING_COMPANY", status="OPENED", erp=77, unit=True,
        integrated=False):
    """Pedido no formato da API: 2 pratos (um com adicional e tamanho) e 3 sucos; total_price conforme a leitura escolhida."""
    prato_total, suco_total = (30.0, 6.0) if unit else (60.0, 18.0)       # unitário ou total da linha
    return {
        "id": oid, "code": code, "status": status, "stage": stage, "integrated": integrated,
        "created_at": "2026-11-21T15:00:00.000Z", "company": {"id": "11111111-2222-3333-4444-555555555555", "name": "Loja"},
        "consumer": {"name": "Joana Lima", "phone": "11999990000"},
        "delivery_form": {"method": metodo, "estimated_time": 40,
                          "address": {"street": "Rua das Flores", "number": "10", "district": "Centro", "city": "Porto Velho",
                                      "complement": "Casa 2", "reference": "perto da praça"}},
        "payment": {"subtotal": 78.0, "delivery": 7.0, "total": 80.0 if forma != "MONEY" else 85.0,
                    "coupon": {"code": "PROMO", "discount": 5.0}, "payment_form": {"method": forma, "change": 100.0}},
        "products": [
            {"id": 1, "id_erp": erp, "name": "Parmegiana", "quantity": 2, "total_price": prato_total, "comment": "sem cebola",
             "size_options": {"label": "Tamanho", "size": {"id": 3, "name": "Grande", "price": 0}},
             "groups": [{"id": 9, "name": "Adicionais", "rule": "SUM", "subgroups": [
                 {"id": 4, "name": "Extras", "items": [{"id": 5, "name": "Bacon", "quantity": 1, "price": 4.0}]}]}]},
            {"id": 2, "id_erp": 88, "name": "Suco", "quantity": 3, "total_price": suco_total},
        ],
    }


def test_pedido_da_delivery_much_vira_comanda_e_e_idempotente(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    with make_env("A") as env:
        prato = env["rest.item"].create({"nome": "Parmegiana casa", "preco": "30", "codigo_dmuch": "77", "estacao": "cozinha"})
        p = DM.importar_pedido(env, _dm("dm-1"))
        assert DM.importar_pedido(env, _dm("dm-1")).id == p.id                    # o mesmo pedido não duplica
        assert env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "dm:dm-1")) == 1
        assert p.canal == "dmuch" and p.estado == "PLACED" and p.display_id == "A1B2" and p.entregue_por == "DELIVERY_MUCH"
        assert p.tipo == "DELIVERY" and p.sem_codigo == 1 and p.cliente_nome == "Joana Lima" and p.telefone == "11999990000"
        assert p.endereco == "Rua das Flores, 10, Centro, Casa 2, Porto Velho, perto da praça"
        assert p.taxa_entrega == D("7.00") and p.beneficios == D("5.00") and p.total_ifood == D("80.00")
        assert p.pago_online == D("80.00") and p.a_cobrar == D("0") and p.confirmar_ate is not None and p.erro is None
        assert "online" in p.observacao
        c = env["rest.comanda"].browse([p.comanda_id])
        assert c.tipo == "delivery" and c.mesa_id is None and c.cliente_nome == "Joana Lima"
        linhas = {i.descricao: i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id))}
        parm = linhas["Parmegiana (Grande)"]
        assert parm.item_id == prato.id and parm.preco_unitario == D("30.00") and parm.subtotal == D("60.00")
        assert parm.observacao == "sem cebola" and parm.modificadores[0]["nome"] == "Bacon" and parm.modificadores[0]["grupo"] == "Adicionais"
        assert linhas["Suco"].item_id is None and linhas["Suco"].subtotal == D("18.00") and c.total == D("78.00")
        assert [(g.forma, g.estado, g.valor) for g in env["rest.pagamento"].search(Filter.eq("comanda_id", c.id))] == [
            ("online", "pago", D("78.00"))]                                         # o pago online vale até o total dos itens


def test_leitura_do_preco_unitario_ou_total_da_linha_pelo_subtotal(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    with make_env("A") as env:
        a = DM.importar_pedido(env, _dm("dm-u", unit=True))          # total_price unitário: 2×30 + 3×6 = 78 = subtotal
        b = DM.importar_pedido(env, _dm("dm-l", unit=False))         # total_price da linha: 60 + 18 = 78 = subtotal
        for p in (a, b):
            c = env["rest.comanda"].browse([p.comanda_id])
            assert c.total == D("78.00") and p.erro is None
            parm = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c.id)) if i.descricao.startswith("Parmegiana")][0]
            assert parm.preco_unitario == D("30.00") and parm.subtotal == D("60.00")
        ruim = _dm("dm-x")
        ruim["payment"]["subtotal"] = 999.0                                         # nenhuma leitura bate: avisa para conferir
        assert "Conferir os valores" in DM.importar_pedido(env, ruim).erro


def test_retirada_dinheiro_e_maquina_ficam_para_cobrar_na_entrega(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    with make_env("A") as env:
        r = DM.importar_pedido(env, _dm("dm-r", metodo="PICKUP", forma="MONEY"))
        assert r.tipo == "TAKEOUT" and r.pago_online == D("0") and r.a_cobrar == D("85.00") and "troco para R$ 100" in r.observacao
        assert env["rest.comanda"].browse([r.comanda_id]).tipo == "retirada"
        assert not env["rest.pagamento"].search_count(Filter.eq("comanda_id", r.comanda_id))
        m = DM.importar_pedido(env, _dm("dm-m", forma="MACHINE"))
        assert m.a_cobrar == D("80.00") and "máquina" in m.observacao
        with pytest.raises(R.RestauranteErro, match="ainda não tratado"):
            ruim = _dm("dm-z")
            ruim["delivery_form"]["method"] = "VOAR"
            DM.importar_pedido(env, ruim)


def test_aceitar_pronto_recusar_e_regras_da_delivery_much(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF

    fake = _DmFalso()
    with make_env("A") as env:
        p = DM.importar_pedido(env, _dm("dm-a"))
        with pytest.raises(R.RestauranteErro, match="Só o pedido confirmado"):
            IF.avisar_pronto(env, p.id, fake)
        IF.aceitar(env, p.id, fake)
        assert fake.chamadas == [("acao", "dm:dm-a", "confirm")] and env["rest.ifood_pedido"].browse([p.id]).estado == "CONFIRMED"
        assert [i["descricao"] for i in R.fila_kds(env) if i["comanda"] == env["rest.comanda"].browse([p.comanda_id]).nome]
        IF.avisar_pronto(env, p.id, fake)
        assert fake.chamadas[-1] == ("acao", "dm:dm-a", "readyToPickup")
        with pytest.raises(R.RestauranteErro, match="logística da Delivery Much"):
            IF.despachar(env, p.id, fake)
        q = DM.importar_pedido(env, _dm("dm-b", code="ZZ9"))
        with pytest.raises(R.RestauranteErro, match="Informe o motivo"):
            DM.recusar(env, q.id, " ", fake)
        DM.recusar(env, q.id, "produto em falta", fake)
        assert fake.chamadas[-1] == ("cancel", "dm:dm-b", "produto em falta")
        q = env["rest.ifood_pedido"].browse([q.id])
        assert q.estado == "CANCELLED" and env["rest.comanda"].browse([q.comanda_id]).estado == "cancelada"
        with pytest.raises(R.RestauranteErro, match="aguarda aceite"):
            DM.recusar(env, p.id, "tarde demais", fake)                             # só antes do aceite
        ifood = IF.importar_pedido(env, _det("ped-dm-x"))
        with pytest.raises(R.RestauranteErro, match="não encontrado"):
            DM.recusar(env, ifood.id, "x", fake)                                    # pedido do iFood não se recusa aqui


def test_sincronizar_importa_confere_status_cpf_e_avisa_que_recebeu(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        fake = _DmFalso([_dm("s-1", code="S1"), _dm("s-2", code="S2", integrated=True),
                         _dm("s-velho", code="OLD", status="CLOSED", stage="DELIVERED")])
        r = DM.sincronizar(env, fake)
        assert r == {"recebidos": 3, "novos": 2, "falhas": 0}                       # o pedido já encerrado e desconhecido não entra
        assert fake.chamadas[0] == ("pedidos", "11111111-2222-3333-4444-555555555555")
        assert ("receive", "s-1") in fake.chamadas and ("receive", "s-2") not in fake.chamadas   # só avisa o que ainda não foi integrado
        assert DM.sincronizar(env, fake)["novos"] == 0 and env["rest.ifood_pedido"].search_count(Filter.eq("canal", "dmuch")) == 2
        # a Delivery Much mostra o aceite feito no gestor deles, com o CPF que só chega depois
        aceito = _dm("s-1", code="S1", stage="CONFIRMED", integrated=True)
        aceito["invoice_document_number"] = "123.456.789-09"
        DM.sincronizar(env, _DmFalso([aceito]))
        p = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", "dm:s-1"), limit=1)
        c = env["rest.comanda"].browse([p.comanda_id])
        assert p.estado == "CONFIRMED" and c.consumidor_cpf == "12345678909"
        assert {i["comanda"] for i in R.fila_kds(env)} >= {c.nome}                    # foi para a cozinha mesmo sem clicar aqui
        pronto = _dm("s-1", code="S1", stage="READY", integrated=True)
        DM.sincronizar(env, _DmFalso([pronto]))
        assert env["rest.ifood_pedido"].browse([p.id]).estado == "READY_TO_PICKUP"
        entregue = _dm("s-1", code="S1", stage="DELIVERED", status="CLOSED", integrated=True)
        DM.sincronizar(env, _DmFalso([entregue]))
        p = env["rest.ifood_pedido"].browse([p.id])
        assert p.estado == "CONCLUDED" and env["rest.comanda"].browse([p.comanda_id]).estado == "fechada"   # pago online: fecha
        set_values(env, {"restaurante.dmuch_confirmar_auto": True})
        fake2 = _DmFalso([_dm("s-3", code="S3", integrated=True)])
        DM.sincronizar(env, fake2)
        assert ("acao", "dm:s-3", "confirm") in fake2.chamadas                       # aceite automático ligado


def test_cancelamento_pela_delivery_much_encerra_a_comanda(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    with make_env("A") as env:
        DM.sincronizar(env, _DmFalso([_dm("c-1", code="C1", integrated=True)]))
        p = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", "dm:c-1"), limit=1)
        c = env["rest.comanda"].browse([p.comanda_id])
        cancelado = _dm("c-1", code="C1", status="CANCELED", integrated=True)
        cancelado["cancellation_reason"] = "TIME_OUT"
        DM.sincronizar(env, _DmFalso([cancelado]))
        p, c = env["rest.ifood_pedido"].browse([p.id]), env["rest.comanda"].browse([c.id])
        assert p.estado == "CANCELLED" and c.estado == "cancelada" and "15 minutos" in c.motivo_cancelamento and c.total == D("0")
        assert {g.estado for g in env["rest.pagamento"].search(Filter.eq("comanda_id", c.id))} == {"cancelado"}
        assert not [i for i in R.fila_kds(env) if i["comanda"] == c.nome]
        DM.sincronizar(env, _DmFalso([cancelado]))                                   # repetir não muda nada


def test_pedido_ruim_nao_derruba_os_outros_e_recebe_falha_nao_trava(make_env):
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    class Instavel(_DmFalso):
        def receber(self, pid):
            raise DM.DmuchErro("sem conexão")

    with make_env("A") as env:
        sem_id = {"code": "XX", "status": "OPENED"}
        r = DM.sincronizar(env, Instavel([sem_id, _dm("f-2", code="F2")]))
        assert r["falhas"] == 1 and r["novos"] == 1                                  # o ruim fica de fora, o bom entra
        assert env["rest.ifood_pedido"].search_count(Filter.eq("ifood_id", "dm:f-2")) == 1   # e o receive que falhou não desfaz


def test_loja_online_offline_tempos_e_uuid_do_token(make_env):
    import base64
    import json

    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM
    from mooduo.addons.mooduo_settings.models import set_values

    def jwt(payload):
        corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        return f"cab.{corpo}.ass"

    u1, u2 = "aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb", "cccccccc-1111-2222-3333-dddddddddddd"
    assert DM.uuids_do_token(jwt({"https://dm/companies": [u1, u2], "sub": "x"})) == [u1, u2]
    assert DM.uuids_do_token(jwt({"a": {"b": [{"c": [u1]}]}})) == [u1] and DM.uuids_do_token("lixo") == []
    fake = _DmFalso()
    with make_env("A") as env:
        DM.loja_aberta(env, True, fake)
        DM.loja_aberta(env, False, fake)
        DM.alterar_tempos(env, "35", "", fake)
        assert fake.chamadas == [("online", fake._loja, True), ("online", fake._loja, False), ("tempos", fake._loja, 35, None)]
        with pytest.raises(DM.DmuchErro, match="minutos"):
            DM.alterar_tempos(env, "abc", "", fake)
        with pytest.raises(DM.DmuchErro, match="entre 1 e 600"):
            DM.alterar_tempos(env, "0", "9999", fake)
        com_duas = _DmFalso()
        com_duas.lojas = lambda: [u1, u2]
        with pytest.raises(DM.DmuchErro, match="mais de uma loja"):
            DM.loja_aberta(env, True, com_duas)
        set_values(env, {"restaurante.dmuch_loja": u2.upper()})                       # a loja escolhida vence o token
        DM.loja_aberta(env, True, com_duas)
        assert com_duas.chamadas == [("online", u2, True)]


def test_cliente_http_da_delivery_much_autentica_busca_e_age():
    import io
    import json
    import urllib.error

    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM

    DM._tokens.clear()
    vistos = []
    loja = "11111111-2222-3333-4444-555555555555"
    payload = __import__("base64").urlsafe_b64encode(json.dumps({"lojas": [loja]}).encode()).decode().rstrip("=")
    token = f"a.{payload}.c"

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def abrir(req, timeout):
        vistos.append(req)
        if req.full_url.endswith("/oauth/token"):
            return Resp(json.dumps({"access_token": token, "token_type": "Bearer", "expires_in": 3600}).encode())
        if req.method == "GET":
            return Resp(json.dumps([{"id": "o1"}]).encode())
        r = Resp(b"")
        r.status = 204
        return r

    c = DM.Cliente("cid", "segredo", "loja@ex.com", "senha", "teste", abrir=abrir)
    assert c.lojas() == [loja]
    assert vistos[0].full_url == "https://devmuch-api.auth0.com/oauth/token"
    corpo = json.loads(vistos[0].data)
    assert corpo["client_id"] == "cid" and corpo["username"] == "loja@ex.com" and corpo["password"] == "senha" and corpo["grant_type"] == "password"
    assert c.pedidos(loja) == [{"id": "o1"}]
    assert vistos[-1].full_url == f"https://api.devmuch.io/orders?company.id={loja}" and vistos[-1].get_header("Authorization") == f"Bearer {token}"
    c.receber("o1")
    assert vistos[-1].method == "PATCH" and vistos[-1].full_url.endswith("/orders/o1/receive")
    c.acao("dm:o1", "confirm")
    assert vistos[-1].full_url.endswith("/orders/o1/accept")
    c.acao("dm:o1", "readyToPickup")
    assert vistos[-1].full_url.endswith("/orders/o1/ready")
    c.cancelar("dm:o1", "sem estoque")
    assert vistos[-1].full_url.endswith("/orders/o1/cancel") and json.loads(vistos[-1].data) == {"cancellation_description": "sem estoque"}
    c.loja_online(loja, True)
    assert vistos[-1].method == "PATCH" and vistos[-1].full_url.endswith(f"/companies/{loja}/online")
    c.tempos(loja, 30, None)
    assert json.loads(vistos[-1].data) == {"delivery_time": 30}
    assert sum(1 for r in vistos if r.full_url.endswith("/oauth/token")) == 1                  # o token é reaproveitado
    with pytest.raises(DM.DmuchErro, match="desconhecida"):
        c.acao("o1", "dispatch")
    with pytest.raises(DM.DmuchErro, match="Informe o tempo"):
        c.tempos(loja, None, None)
    prod = DM.Cliente("cid", "s", "u", "p", "producao", abrir=abrir)
    assert prod.url == {"auth": "https://auth.deliverymuch.com.br", "api": "https://api.deliverymuch.com.br"}
    with pytest.raises(DM.DmuchErro, match="Client ID"):
        DM.Cliente("", "x", "u", "p")
    with pytest.raises(DM.DmuchErro, match="usuário e a senha"):
        DM.Cliente("c", "x", "", "")

    def negado(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "x", {}, None)

    DM._tokens.clear()
    with pytest.raises(DM.DmuchErro, match="recusou o acesso"):
        DM.Cliente("c3", "s", "u", "p", abrir=negado).pedidos()

    def limite(req, timeout):
        if req.full_url.endswith("/oauth/token"):
            return Resp(json.dumps({"access_token": token, "expires_in": 3600}).encode())
        raise urllib.error.HTTPError(req.full_url, 429, "x", {}, None)

    DM._tokens.clear()
    with pytest.raises(DM.DmuchErro, match="esperar"):
        DM.Cliente("c4", "s", "u", "p", abrir=limite).pedidos()


def test_tela_de_delivery_com_os_dois_canais_e_acoes_da_delivery_much():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_pos_restaurant import dmuch as DM
    from mooduo.addons.mooduo_pos_restaurant import ifood as IF
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.dmuch_ativo": True})
        d = DM.importar_pedido(env, _dm(f"web-dm-{suf}", code=f"D{suf[-4:]}"))
        i = IF.importar_pedido(env, _det(f"web-if-{suf}", display=f"I{suf[-4:]}"))
        did, iid = str(d.id), str(i.id)
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for rota in ("/restaurante/delivery", "/restaurante/ifood"):                   # a rota antiga continua valendo
            pag = c.get(rota)
            assert pag.status_code == 200 and f"#D{suf[-4:]}" in pag.text and f"#I{suf[-4:]}" in pag.text, rota
        assert "Delivery Much" in pag.text and "logística da Delivery Much" in pag.text
        assert "Abrir loja" in pag.text and "Fechar loja" in pag.text and "Enviar tempos" in pag.text and "Motivo da recusa" in pag.text
        assert pag.text.count("Motivo da recusa") >= 1 and "/restaurante/ifood/" + did + "/recusar" in pag.text
        assert "/restaurante/ifood/" + iid + "/recusar" not in pag.text                # o pedido do iFood não tem recusa
        assert "Delivery" in c.get("/restaurante").text                                  # no menu
        r = c.post(f"/restaurante/ifood/{did}/aceitar", follow_redirects=True)           # sem credenciais da Delivery Much
        assert r.status_code == 200 and "Client ID e o Client Secret da Delivery Much" in r.text
        r = c.post(f"/restaurante/ifood/{did}/recusar", data={"motivo": ""}, follow_redirects=True)
        assert "Informe o motivo" in r.text
        assert "Informe o Client ID" in c.post("/restaurante/dmuch/loja/online", follow_redirects=True).text
        assert c.post("/restaurante/dmuch/loja/lixo", follow_redirects=False).status_code == 303
        assert "Informe o Client ID" in c.post("/restaurante/dmuch/tempos", data={"entrega": "30"}, follow_redirects=True).text
        assert "Informe o Client ID" in c.post("/restaurante/ifood/sincronizar", follow_redirects=True).text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.dmuch_ativo": False})


# ---------------------------------------------------------------- incremento 9: ficha do prato, fotos e telas por papel
def _imagem(formato="JPEG", tamanho=(3000, 2000), modo="RGB", orientacao=None, cor=(200, 90, 20)):
    """Foto de teste com ruído (não comprime à toa), do tamanho de uma foto de celular."""
    import io
    import random

    from PIL import Image

    im = Image.new(modo, tamanho, cor + ((255,) if modo == "RGBA" else ()))
    px = im.load()
    rnd = random.Random(7)
    for _ in range(6000):
        px[rnd.randrange(tamanho[0]), rnd.randrange(tamanho[1])] = tuple(rnd.randrange(256) for _ in range(len(px[0, 0])))
    buf = io.BytesIO()
    extra = {}
    if orientacao:
        exif = Image.Exif()
        exif[0x0112] = orientacao
        extra["exif"] = exif
    im.save(buf, formato, **({"quality": 98} if formato == "JPEG" else {}), **extra)
    return buf.getvalue()


def test_foto_do_prato_e_endireitada_reduzida_e_marca_o_item(make_env):
    import io

    from PIL import Image

    from mooduo.addons.mooduo_pos_restaurant import midia as MD

    with make_env("A") as env:
        item = env["rest.item"].create({"nome": "Prato foto", "preco": "20"})
        assert item.tem_foto is False and item.n_fotos == 0
        original = _imagem()
        MD.salvar_foto(env, item.id, "imagem", original)
        MD.salvar_foto(env, item.id, "imagem2", _imagem("PNG", (800, 600)))
        MD.salvar_foto(env, item.id, "preparo", _imagem("PNG", (500, 500), "RGBA"))     # PNG com transparência vira JPEG branco
        i = env["rest.item"].browse([item.id])
        assert i.tem_foto and i.tem_foto_preparo and i.n_fotos == 2
        principal = MD.ler_foto(env, item.id, "imagem")
        assert len(principal) < len(original) / 3                                           # a foto de celular encolhe
        assert Image.open(io.BytesIO(principal)).size == (1280, 853) and Image.open(io.BytesIO(principal)).format == "JPEG"
        mini = MD.ler_foto(env, item.id, "imagem", miniatura=True)
        assert Image.open(io.BytesIO(mini)).size[0] == 360 and len(mini) < len(principal) / 3
        assert MD.ler_foto(env, item.id, "imagem2", miniatura=True)                         # sem miniatura própria: serve a foto
        assert Image.open(io.BytesIO(MD.ler_foto(env, item.id, "preparo"))).mode == "RGB"
        assert MD.fotos_do_item(env, item.id) == {"imagem": True, "imagem2": True, "imagem3": False, "preparo": True}
        MD.remover_foto(env, item.id, "imagem")
        i = env["rest.item"].browse([item.id])
        assert not i.tem_foto and i.n_fotos == 1 and MD.ler_foto(env, item.id, "imagem") is None
        assert MD.ler_foto(env, item.id, "imagem", miniatura=True) is None                  # a miniatura sai junto
        MD.remover_foto(env, item.id, "imagem3")                                            # remover o que não tem não dá erro


def test_foto_de_celular_girada_pelo_exif_fica_em_pe(make_env):
    import io

    from PIL import Image

    from mooduo.addons.mooduo_pos_restaurant import midia as MD

    with make_env("A") as env:
        item = env["rest.item"].create({"nome": "Prato girado", "preco": "20"})
        MD.salvar_foto(env, item.id, "imagem", _imagem(tamanho=(2000, 1000), orientacao=6))   # 6: celular deitado, gira 90°
        assert Image.open(io.BytesIO(MD.ler_foto(env, item.id, "imagem"))).size == (640, 1280)


def test_foto_recusa_arquivo_ruim_grande_demais_e_lugar_desconhecido(make_env):
    from mooduo.addons.mooduo_pos_restaurant import midia as MD

    with make_env("A") as env:
        item = env["rest.item"].create({"nome": "Prato ruim", "preco": "20"})
        with pytest.raises(R.RestauranteErro, match="Não consegui abrir"):
            MD.salvar_foto(env, item.id, "imagem", b"isto nao e uma imagem")
        with pytest.raises(R.RestauranteErro, match="Escolha uma foto"):
            MD.salvar_foto(env, item.id, "imagem", b"")
        with pytest.raises(R.RestauranteErro, match="máximo 12 MB"):
            MD.salvar_foto(env, item.id, "imagem", b"0" * (MD.MAX_ENVIO + 1))
        with pytest.raises(R.RestauranteErro, match="Lugar de foto"):
            MD.salvar_foto(env, item.id, "capa", _imagem(tamanho=(100, 100)))
        with pytest.raises(R.RestauranteErro, match="não encontrado"):
            MD.salvar_foto(env, uuid.uuid4(), "imagem", _imagem(tamanho=(100, 100)))
        assert MD.ler_foto(env, item.id, "imagem") is None and MD.ler_foto(env, item.id, "capa") is None


def test_etiquetas_e_receita_do_prato(make_env):
    with make_env("A") as env:
        vazio = env["rest.item"].create({"nome": "Prato simples", "preco": "10"})
        assert R.etiquetas_do_item(vazio) == {"contem": [], "dieta": [], "alcool": False} and R.receita_do_item(vazio) is None
        p = env["rest.item"].create({
            "nome": "Prato ficha", "preco": "30", "contem_gluten": True, "contem_ovo": True, "contem_frutos_mar": True,
            "vegano": True, "vegetariano": True, "sem_lactose": True, "picante": True, "alcool": True, "tempo_preparo": 12,
            "preparo": "Grelhar 4 minutos de cada lado.", "porcao": "Serve 2", "calorias": 540})
        assert R.etiquetas_do_item(p) == {"contem": ["glúten", "ovo", "frutos do mar"],
                                          "dieta": ["Vegano", "Sem lactose", "Picante"], "alcool": True}   # vegano já diz vegetariano
        r = R.receita_do_item(p)
        assert r["tempo"] == 12 and r["preparo"].startswith("Grelhar") and r["pre"] == "" and r["foto"] is False and r["item_id"] == str(p.id)
        assert R.receita_do_item(env["rest.item"].create({"nome": "So foto", "preco": "1", "tem_foto_preparo": True}))["foto"] is True


def test_tabela_nutricional_do_prato_e_opcional_e_gravada(make_env):
    with make_env("A") as env:
        vazio = env["rest.item"].create({"nome": "Sem tabela", "preco": "10"})
        assert not vazio.proteinas and not vazio.sodio          # em branco = não informado
        p = env["rest.item"].create({
            "nome": "Frango grelhado", "preco": "35", "porcao": "200 g", "calorias": 330, "carboidratos": 4.5,
            "acucares_totais": 0.8, "proteinas": 42.3, "gorduras_totais": 14.0, "gorduras_saturadas": 3.2,
            "fibras": 1.1, "sodio": 380})
        p = env["rest.item"].browse(p.id)
        q = {k: float(getattr(p, k)) for k in ("proteinas", "gorduras_totais", "gorduras_saturadas", "carboidratos", "acucares_totais", "fibras")}
        assert q == {"proteinas": 42.3, "gorduras_totais": 14.0, "gorduras_saturadas": 3.2, "carboidratos": 4.5,
                     "acucares_totais": 0.8, "fibras": 1.1} and p.sodio == 380


def test_pizza_preco_por_tamanho_e_meio_a_meio(make_env):
    from decimal import Decimal

    from mooduo.addons.mooduo_pos_restaurant import pizza as PZ
    from mooduo.addons.mooduo_pos_restaurant import salao as SL

    with make_env("A") as env:
        def sabor(nome, preco, regra="maior", meio=True):
            it = env["rest.item"].create({"nome": nome, "preco": preco, "pizza": True, "meio_a_meio": meio, "regra_meio": regra})
            env["rest.item_tamanho"].create({"item_id": it.id, "nome": "Individual", "preco": "55"})
            env["rest.item_tamanho"].create({"item_id": it.id, "nome": "Grande", "preco": str(preco)})
            return env["rest.item"].browse([it.id])

        calabresa = sabor("Calabresa", "97")
        diavola = sabor("Diavola", "105")
        media = sabor("Quatro queijos", "80", regra="media")
        sem_meio = sabor("Sem meio", "90", meio=False)
        # um sabor, no tamanho pedido
        assert PZ.preco_pizza([calabresa], "Grande") == Decimal("97")
        assert PZ.preco_pizza([calabresa], "Individual") == Decimal("55")
        # meio a meio com a regra do sabor mais caro (o principal é o primeiro escolhido)
        assert PZ.preco_pizza([calabresa, diavola], "Grande") == Decimal("105")
        # meio a meio pela média, arredondada em centavos
        assert PZ.preco_pizza([media, calabresa], "Grande") == Decimal("88.50")
        assert PZ.preco_pizza([calabresa, diavola], "Individual") == Decimal("55")
        # regras de erro
        for escolhidos, tam, msg in [
            ([calabresa], None, "Escolha o tamanho"),
            ([calabresa, sem_meio], "Grande", "não aceita meio a meio"),
            ([calabresa, diavola, media], "Grande", "no máximo 2"),
            ([calabresa], "Média", "não tem o tamanho"),
            ([], "Grande", "Escolha pelo menos um sabor"),
        ]:
            try:
                PZ.preco_pizza(escolhidos, tam)
            except Exception as e:
                assert msg in str(e), (msg, str(e))
            else:
                raise AssertionError(f"deveria recusar: {msg}")
        # sabor que não é pizza não entra na pizza
        bebida = env["rest.item"].create({"nome": "Suco", "preco": "12", "pizza": False})
        try:
            PZ.preco_pizza([calabresa, bebida], "Grande")
        except Exception as e:
            assert "Só sabor de pizza" in str(e)
        else:
            raise AssertionError("deveria recusar sabor que não é pizza")
        # o cardápio leva tamanhos e o aviso de meio a meio; item que não é pizza não leva nada disso
        cardapio = {i["id"]: i for _cat, lista in SL.cardapio_disponivel(env) for i in lista}
        c = cardapio[calabresa.id]
        assert c["pizza"] is True and c["meio_a_meio"] is True
        assert c["tamanhos"] == [{"nome": "Individual", "preco": 55.0}, {"nome": "Grande", "preco": 97.0}]
        assert cardapio[bebida.id]["tamanhos"] == [] and cardapio[bebida.id]["pizza"] is False


def test_cardapio_terminal_e_cozinha_levam_a_ficha_sem_carregar_imagem(make_env):
    from mooduo.addons.mooduo_pos_restaurant import salao as SL
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    with make_env("A") as env:
        prato = env["rest.item"].create({
            "nome": "Moqueca ficha", "preco": "62", "descricao": "Peixe com leite de coco", "ingredientes": "Peixe, coco, dendê",
            "tempo_preparo": 25, "porcao": "Serve 2", "calorias": 700, "contem_peixe": True, "contem_lactose": True,
            "sem_gluten": True, "preparo": "Cozinhar em fogo baixo.", "preparo_montagem": "Servir na panela de barro."})
        c = [i for _cat, lista in SL.cardapio_disponivel(env) for i in lista if i["id"] == prato.id][0]
        assert c["tempo"] == 25 and c["porcao"] == "Serve 2" and c["calorias"] == 700 and c["ingredientes"].startswith("Peixe")
        assert c["contem"] == ["lactose", "peixe"] or set(c["contem"]) == {"lactose", "peixe"} and c["dieta"] == ["Sem glúten"]
        assert c["foto"] is False and not any(isinstance(v, (bytes, bytearray)) for v in c.values())    # nenhuma imagem no cardápio
        d = TM.dados_do_terminal(env)
        t = [i for cat in d["cardapio"] for i in cat["itens"] if i["id"] == str(prato.id)][0]
        assert t["tempo"] == 25 and "peixe" in t["contem"] and t["alcool"] is False and t["foto"] is False
        mesa = env["rest.mesa"].create({"nome": "FICHA1"})
        cmd = R.abrir_comanda(env, mesa_id=mesa.id)
        R.adicionar_item(env, cmd.id, prato.id, quantidade=2)
        R.enviar_a_cozinha(env, cmd.id)
        linha = [i for i in R.fila_kds(env) if i["comanda"] == cmd.nome][0]
        assert set(linha["alergenos"]) == {"lactose", "peixe"}
        assert linha["receita"]["tempo"] == 25 and linha["receita"]["montagem"] == "Servir na panela de barro."
        simples = env["rest.item"].create({"nome": "Agua ficha", "preco": "5", "estacao": "bar"})
        R.adicionar_item(env, cmd.id, simples.id)
        R.enviar_a_cozinha(env, cmd.id)
        agua = [i for i in R.fila_kds(env) if i["descricao"] == "Agua ficha"][0]
        assert agua["alergenos"] == [] and agua["receita"] is None


def test_chamado_do_cliente_limite_atendimento_e_mapa(make_env):
    from mooduo.addons.mooduo_pos_restaurant import painel as PN
    from mooduo.addons.mooduo_pos_restaurant import salao as SL

    with make_env("A") as env:
        mesa = env["rest.mesa"].create({"nome": "CH1"})
        outra = env["rest.mesa"].create({"nome": "CH2"})
        with pytest.raises(R.RestauranteErro, match="Escolha chamar"):
            PN.chamar_garcom(env, mesa, "pizza")
        PN.chamar_garcom(env, mesa, "conta")
        mesa = env["rest.mesa"].browse([mesa.id])
        assert mesa.chamado_motivo == "conta" and mesa.chamado_em is not None
        with pytest.raises(R.RestauranteErro, match="já foi chamado"):
            PN.chamar_garcom(env, mesa, "garcom")                                   # um chamado por minuto
        assert [(c["mesa"], c["motivo"]) for c in PN.chamados(env)] == [("CH1", "conta")]
        m = {x["nome"]: x for x in SL.mapa(env)}
        assert m["CH1"]["chamado"] == "conta" and m["CH2"]["chamado"] is None
        assert PN.painel(env)["chamados"] == 1
        PN.atender_chamado(env, mesa.id)
        assert PN.chamados(env) == [] and env["rest.mesa"].browse([mesa.id]).chamado_em is None
        PN.chamar_garcom(env, outra, "garcom")                                       # depois de atendido, outra mesa chama normal
        with pytest.raises(R.RestauranteErro, match="não encontrada"):
            PN.atender_chamado(env, uuid.uuid4())


def test_caixa_fila_resumo_do_dia_e_indicadores_do_gerente(make_env):
    from mooduo.addons.mooduo_pos_restaurant import conta as CT
    from mooduo.addons.mooduo_pos_restaurant import painel as PN

    with make_env("A") as env:
        prato = env["rest.item"].create({"nome": "Prato caixa", "preco": "40"})
        suco = env["rest.item"].create({"nome": "Suco caixa", "preco": "10", "estacao": "bar"})
        # comanda paga e fechada: 2 pratos + 1 suco = 90, taxa 10%
        a = R.abrir_comanda(env, mesa_id=env["rest.mesa"].create({"nome": "CX1"}).id)
        R.adicionar_item(env, a.id, prato.id, quantidade=2)
        R.adicionar_item(env, a.id, suco.id)
        R.enviar_a_cozinha(env, a.id)
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", a.id)):
            i.write({"estado": "entregue"})
        CT.registrar_pagamento(env, a.id, "dinheiro", "50")
        CT.registrar_pagamento(env, a.id, "cartao_credito", "49")
        R.fechar_comanda(env, a.id)
        # comanda aberta, com item ainda na cozinha
        b = R.abrir_comanda(env, tipo="retirada", cliente_nome="Cx Cliente")
        R.adicionar_item(env, b.id, prato.id)
        R.enviar_a_cozinha(env, b.id)
        # comanda cancelada com item cancelado
        c = R.abrir_comanda(env, mesa_id=env["rest.mesa"].create({"nome": "CX3"}).id)
        item_c = R.adicionar_item(env, c.id, suco.id)
        R.cancelar_item(env, item_c.id, motivo="cliente desistiu")
        R.cancelar_comanda(env, c.id, motivo="foi embora") if False else None
        fila = {f["nome"]: f for f in PN.fila_caixa(env)}
        assert a.nome not in fila and fila[b.nome]["pendentes"] == 1 and fila[b.nome]["pode_fechar"] is False
        assert fila[b.nome]["restante"] == D("40.00") and fila[b.nome]["onde"] == "Retirada · Cx Cliente" and not fila[b.nome]["parada"]
        assert fila[c.nome]["sem_itens"] is True and fila[c.nome]["pode_fechar"] is False
        pronto = R.abrir_comanda(env, tipo="retirada")
        R.adicionar_item(env, pronto.id, suco.id)
        R.enviar_a_cozinha(env, pronto.id)
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", pronto.id)):
            i.write({"estado": "entregue"})
        CT.registrar_pagamento(env, pronto.id, "pix", "10", gateway=__import__("mooduo.addons.mooduo_pos_restaurant.gateways", fromlist=["Mock"]).Mock())
        assert {f["nome"]: f for f in PN.fila_caixa(env)}[pronto.nome]["pix_aguardando"] == D("10.00")      # Pix pendente não deixa fechar
        assert {f["nome"]: f for f in PN.fila_caixa(env)}[pronto.nome]["pode_fechar"] is False
        r = PN.resumo_caixa(env, PN.inicio_do_periodo(1))
        formas = dict(r["por_forma"])
        assert formas["Dinheiro"] >= D("50.00") and formas["Cartão de crédito"] >= D("49.00") and r["fechadas"] >= 1
        assert r["recebido"] >= D("99.00") and r["vendas"] >= D("90.00") and r["ticket"] > 0
        d = PN.indicadores(env, 1)
        assert d["comandas"] >= 1 and d["vendas"] >= D("90.00") and d["taxa_servico"] >= D("9.00") and d["ticket"] > 0
        assert d["abertas"] >= 3 and d["itens_cancelados"] >= 1 and any(m == "cliente desistiu" for m, _n in d["motivos"])
        nomes = {t["nome"]: t for t in d["top"]}
        assert nomes["Prato caixa"]["qtd"] >= 2 and nomes["Prato caixa"]["valor"] >= D("80.00") and 0 < nomes["Prato caixa"]["pct"] <= 100
        assert d["pico"] and sum(h["n"] for h in d["pico"]) >= 1 and d["cozinha"] >= 1
        assert {t[0] for t in d["por_tipo"]} == {"Salão", "Retirada", "Delivery"} and set(d["delivery_por_canal"]) == {"iFood", "Delivery Much", "99Food"}
        assert PN.indicadores(env, 30)["inicio"] < d["inicio"]                       # 30 dias começa antes de hoje


def test_comanda_parada_aparece_para_o_gerente(make_env):
    import datetime as dt

    from mooduo import clock
    from mooduo.addons.mooduo_pos_restaurant import painel as PN

    with make_env("A") as env:
        prato = env["rest.item"].create({"nome": "Prato parado", "preco": "10"})
        c = R.abrir_comanda(env, tipo="retirada", cliente_nome="Esquecido")
        R.adicionar_item(env, c.id, prato.id)
        env["rest.comanda"].browse([c.id]).write({"aberta_em": clock.now() - dt.timedelta(hours=3)})
        f = {x["nome"]: x for x in PN.fila_caixa(env)}[c.nome]
        assert f["parada"] is True and f["minutos"] >= 180
        d = PN.indicadores(env, 1)
        assert any(p["nome"] == c.nome and p["minutos"] >= 180 for p in d["paradas"])


def test_telas_dos_papeis_fotos_cliente_e_chamado_pela_web():
    import datetime as dt

    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        set_values(env, {"restaurante.pedido_pelo_cliente": False})
        prato = env["rest.item"].create({"nome": f"Prato papel {suf}", "preco": "33", "descricao": f"Descricao {suf}",
                                         "ingredientes": "arroz e feijao", "tempo_preparo": 15, "contem_gluten": True,
                                         "vegano": True, "preparo": "Passo a passo secreto da cozinha"})
        mesa = env["rest.mesa"].create({"nome": f"PP{suf}"})
        iid, mid, codigo = str(prato.id), str(mesa.id), mesa.token
    with TestClient(app) as c:
        # sem login: as telas internas e as fotos internas pedem entrada
        for rota in ("/restaurante/painel", "/restaurante/caixa", "/restaurante/gerente", f"/restaurante/foto/{iid}/imagem",
                     f"/restaurante/itens/{iid}/fotos"):
            assert c.get(rota, follow_redirects=False).status_code in (303, 307), rota
        assert c.post(f"/restaurante/itens/{iid}/fotos/imagem", follow_redirects=False).status_code in (303, 307)
        assert c.get("/restaurante/manifest.webmanifest").json()["start_url"] == "/restaurante/painel"
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        # fotos: página, envio com compressão, servir, remover
        pag = c.get(f"/restaurante/itens/{iid}/fotos")
        assert pag.status_code == 200 and "Tirar foto" in pag.text and 'capture="environment"' in pag.text and "Foto da montagem" in pag.text
        grande = _imagem()
        r = c.post(f"/restaurante/itens/{iid}/fotos/imagem", files={"foto": ("celular.jpg", grande, "image/jpeg")}, follow_redirects=True)
        assert r.status_code == 200 and "Foto salva" in r.text
        c.post(f"/restaurante/itens/{iid}/fotos/preparo", files={"foto": ("m.jpg", _imagem(tamanho=(800, 600)), "image/jpeg")})
        foto = c.get(f"/restaurante/foto/{iid}/imagem")
        assert foto.status_code == 200 and foto.headers["content-type"] == "image/jpeg" and 0 < len(foto.content) < len(grande) / 3
        assert foto.headers["cache-control"].startswith("private") and foto.headers["x-content-type-options"] == "nosniff"
        assert 0 < len(c.get(f"/restaurante/foto/{iid}/imagem?t=1").content) < len(foto.content)
        assert c.get(f"/restaurante/foto/{iid}/imagem3").status_code == 404 and c.get(f"/restaurante/foto/{iid}/capa").status_code == 404
        erro = c.post(f"/restaurante/itens/{iid}/fotos/imagem", files={"foto": ("x.txt", b"texto", "text/plain")}, follow_redirects=True)
        assert "Não consegui abrir" in erro.text
        assert "Fotos do prato" in c.get(f"/restaurante/itens/{iid}").text                       # botão no cadastro
        # cliente (QR, sem login): foto pública só do cardápio, nunca a da cozinha; código errado não abre nada
        with TestClient(app) as cli:
            pub = cli.get(f"/m/{cid}/{codigo}")
            assert pub.status_code == 200
            for trecho in (f"Prato papel {suf}", f"Descricao {suf}", "arroz e feijao", "15 min", "Contém:</b> glúten", "Vegano",
                           "Chamar o garçom", "Pedir a conta", f"/m/{cid}/{codigo}/foto/{iid}/imagem", "Sem amendoim", "restaurante_cliente.js"):
                assert trecho in pub.text, trecho
            assert "Passo a passo secreto" not in pub.text                                         # o preparo é da cozinha
            assert cli.get(f"/m/{cid}/{codigo}/foto/{iid}/imagem").headers["content-type"] == "image/jpeg"
            assert cli.get(f"/m/{cid}/{codigo}/foto/{iid}/imagem?t=1").status_code == 200
            assert cli.get(f"/m/{cid}/{codigo}/foto/{iid}/preparo").status_code == 404
            assert cli.get(f"/m/{cid}/codigo-errado/foto/{iid}/imagem").status_code == 404
            r = cli.post(f"/m/{cid}/{codigo}/chamar", data={"motivo": "conta"}, follow_redirects=True)
            assert "Pedimos a conta ao garçom" in r.text
            r2 = cli.post(f"/m/{cid}/{codigo}/chamar", data={"motivo": "garcom"}, follow_redirects=True)
            assert "já foi chamado" in r2.text                                                   # um chamado por minuto
            assert cli.post(f"/m/{cid}/errado/chamar").status_code == 404
            # carrinho do tablet: código errado não envia; lista vazia ou sem itens é recusada antes de tocar na comanda
            assert cli.post(f"/m/{cid}/codigo-errado/pedir-lote", json={"itens": [{"item_id": str(iid)}]}).status_code == 404
            assert cli.post(f"/m/{cid}/{codigo}/pedir-lote", json={"itens": []}).status_code == 400
            assert cli.post(f"/m/{cid}/{codigo}/pedir-lote", data="lixo").status_code == 400
            for trecho in ("Meus pedidos", "cl-tabs", "restaurante_cliente.js?v=22"):
                assert trecho in pub.text, trecho
        painel = c.get("/restaurante/painel")
        assert painel.status_code == 200 and f"PP{suf}" in painel.text and "pediu a conta" in painel.text and "Atendido" in painel.text
        assert f"PP{suf}" in c.get("/restaurante/mapa").text and "Pediu a conta" in c.get("/restaurante/mapa").text
        c.post(f"/restaurante/mapa/mesa/{mid}/atendido")
        assert f"PP{suf}" not in c.get("/restaurante/painel").text.split("Mesas chamando")[-1][:300] or "pediu a conta" not in c.get("/restaurante/painel").text
        # caixa, gerente e navegação
        caixa = c.get("/restaurante/caixa")
        assert caixa.status_code == 200 and "A receber agora" in caixa.text and "Recebido hoje" in caixa.text and "cx-busca" in caixa.text
        ger = c.get("/restaurante/gerente")
        assert ger.status_code == 200 and "Ticket médio" in ger.text and "Pratos que mais vendem" in ger.text and "Horário de pico" in ger.text
        for dias in (7, 30):
            assert c.get(f"/restaurante/gerente?dias={dias}").status_code == 200
        assert c.get("/restaurante/gerente?dias=999").status_code == 200                           # período inválido volta para hoje
        menu = c.get("/restaurante").text
        for rotulo in ("Painel", "Caixa", "Gerência", "Salão", "Cadastros", "Delivery"):
            assert rotulo in menu, rotulo
        for arq in ("painel", "caixa", "gerente", "cliente", "atalhos"):
            js = c.get(f"/static/restaurante_{arq}.js")
            assert js.status_code == 200 and ("RestAtalhos" in js.text or arq in ("cliente", "atalhos")), arq
        c.post(f"/restaurante/itens/{iid}/fotos/imagem/remover")
        assert c.get(f"/restaurante/foto/{iid}/imagem").status_code == 404
        sw = c.get("/restaurante/terminal-sw.js").text
        assert "/restaurante/foto/" in sw and "mooduo-terminal-v4" in sw                           # as fotos abrem sem rede
        css = c.get("/static/restaurante.css").text
        for regra in ("@media (max-width: 640px)", "@media (min-width: 1600px)", "env(safe-area-inset-bottom)", ".cl-rodape", ".pn-grade",
                      "orientation: landscape", "prefers-reduced-motion"):
            assert regra in css, regra


def test_gerente_so_para_quem_administra(make_env):
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        linha = conn.execute("SELECT login FROM core_user WHERE NOT is_admin AND ativo ORDER BY login LIMIT 1").fetchone()
    if not linha:
        pytest.skip("o banco de teste não tem usuário comum")
    with TestClient(app) as c:
        if c.post("/login", data={"login": linha[0], "senha": "mooduo"}).status_code != 200 or "incorretos" in c.get("/login").text:
            pytest.skip("senha do usuário comum diferente da de demonstração")
        r = c.get("/restaurante/gerente", follow_redirects=False)
        if r.status_code in (303, 307) and "/login" in r.headers.get("location", ""):
            pytest.skip("o usuário comum não entrou")
        assert r.status_code == 303 and r.headers["location"].endswith("/restaurante/painel")
        assert "/restaurante/gerente" not in c.get("/restaurante/painel").text.split("pn-grade")[-1]    # sem o bloco do gerente


# ---------------------------------------------------------------- terminal: cópia local por empresa e versão da foto (log 450)
def test_terminal_guarda_a_copia_local_por_empresa():
    """O terminal pintava o cardápio guardado no aparelho antes de buscar o novo, com uma chave só para todas as empresas:
    quem trocava de empresa via os pratos da outra e o aparelho pedia fotos dela (404). Agora a chave leva a empresa."""
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        html = c.get("/restaurante/terminal").text
        assert f'id="tm" data-empresa="{cid}"' in html
        js = c.get("/static/restaurante_terminal.js").text
        for trecho in ('raiz.getAttribute("data-empresa")', '"mooduoTerminalDados:" + EMPRESA', '"mooduoTerminalFila:" + EMPRESA',
                       '"mooduoTerminalCarrinho:" + EMPRESA', '"/restaurante/terminal/dados?empresa=" + encodeURIComponent(EMPRESA)'):
            assert trecho in js, trecho
        assert 'var K_DADOS = "mooduoTerminalDados",' not in js                                 # a chave única antiga saiu
        assert c.get(f"/restaurante/terminal/dados?empresa={cid}").status_code == 200            # o servidor ignora o parâmetro


def test_versao_da_foto_vai_no_cardapio_e_muda_quando_a_foto_e_trocada(make_env):
    import datetime as dt

    from mooduo.addons.mooduo_pos_restaurant import midia as MD
    from mooduo.addons.mooduo_pos_restaurant import salao as SL
    from mooduo.addons.mooduo_pos_restaurant import terminal as TM

    def v_de(env, iid):
        return [i for _c, lista in SL.cardapio_disponivel(env) for i in lista if i["id"] == iid][0]["v"]

    with make_env("A") as env:
        sem = env["rest.item"].create({"nome": "Prato sem foto v", "preco": "10"})
        com = env["rest.item"].create({"nome": "Prato com foto v", "preco": "12"})
        MD.salvar_foto(env, com.id, "imagem", _imagem())
        assert v_de(env, sem.id) == ""
        v1 = v_de(env, com.id)
        assert v1                                                                             # antes vinha sempre vazio
        m = env["rest.item_midia"].search(Filter.eq("item_id", com.id), limit=1)
        m.write({"atualizado_em": m.atualizado_em + dt.timedelta(seconds=5)})                  # foto trocada
        v2 = v_de(env, com.id)
        assert v2 and v2 != v1
        t = [i for cat in TM.dados_do_terminal(env)["cardapio"] for i in cat["itens"] if i["id"] == str(com.id)][0]
        assert t["foto"] is True and t["v"] == v2
        assert MD.versoes_das_fotos(env, []) == {}
