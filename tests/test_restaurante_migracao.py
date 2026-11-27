"""Migração de mesa: mover, juntar, trocar, trocar de lugar e dividir a conta."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_pos_restaurant import migracao as MG
from mooduo.addons.mooduo_pos_restaurant import salao as SL
from mooduo.addons.mooduo_pos_restaurant import servico as R
from mooduo.addons.mooduo_pos_restaurant.servico import RestauranteErro


def _cena(env, sufixo):
    a = env["rest.mesa"].create({"nome": f"MA{sufixo}", "lugares": 4, "linha": 1, "coluna": 1})
    b = env["rest.mesa"].create({"nome": f"MB{sufixo}", "lugares": 4, "linha": 1, "coluna": 2})
    c = env["rest.mesa"].create({"nome": f"MC{sufixo}", "lugares": 2, "linha": 2, "coluna": 1})
    pizza = env["rest.item"].create({"nome": f"Pizza {sufixo}", "preco": "40"})
    suco = env["rest.item"].create({"nome": f"Suco {sufixo}", "preco": "10"})
    return a, b, c, pizza, suco


def test_mover_comanda_para_mesa_livre(make_env):
    with make_env("A") as env:
        a, b, c, pizza, _s = _cena(env, "1")
        cmd = SL.abrir_mesa(env, a.id)
        R.adicionar_item(env, cmd.id, pizza.id, quantidade=2)
        modo, res = MG.migrar_mesa(env, a.id, b.id)                         # auto: destino livre
        assert modo == "mover" and res.id == cmd.id
        assert SL.comanda_aberta_da_mesa(env, b.id).id == cmd.id and not SL.comanda_aberta_da_mesa(env, a.id)
        assert "Veio da MA1 para a MB1" in env["rest.comanda"].browse([cmd.id]).observacao


def test_ocupadas_exigem_escolha_e_juntar_soma_as_contas(make_env):
    with make_env("A") as env:
        a, b, c, pizza, suco = _cena(env, "2")
        ca, cb = SL.abrir_mesa(env, a.id), SL.abrir_mesa(env, b.id)
        R.adicionar_item(env, ca.id, pizza.id, quantidade=1)
        R.adicionar_item(env, cb.id, suco.id, quantidade=3)
        with pytest.raises(RestauranteErro, match="juntar as contas ou trocar"):
            MG.migrar_mesa(env, a.id, b.id)
        modo, res = MG.migrar_mesa(env, a.id, b.id, "juntar")
        assert modo == "juntar" and res.id == cb.id
        assert env["rest.comanda"].browse([cb.id]).total == D("70.00")       # 40 + 3×10
        origem = env["rest.comanda"].browse([ca.id])
        assert origem.estado == "cancelada" and "Juntada" in origem.motivo_cancelamento and origem.total == 0
        assert not SL.comanda_aberta_da_mesa(env, a.id)


def test_juntar_nao_mistura_pagamento_recebido(make_env):
    with make_env("A") as env:
        a, b, c, pizza, suco = _cena(env, "3")
        ca, cb = SL.abrir_mesa(env, a.id), SL.abrir_mesa(env, b.id)
        R.adicionar_item(env, ca.id, pizza.id)
        R.adicionar_item(env, cb.id, suco.id)
        env["rest.pagamento"].create({"comanda_id": ca.id, "forma": "dinheiro", "valor": "10", "estado": "pago", "pessoa": "X"})
        with pytest.raises(RestauranteErro, match="pagamento recebido"):
            MG.migrar_mesa(env, a.id, b.id, "juntar")


def test_trocar_mesas_ocupadas_mantem_cada_conta(make_env):
    with make_env("A") as env:
        a, b, c, pizza, suco = _cena(env, "4")
        ca, cb = SL.abrir_mesa(env, a.id), SL.abrir_mesa(env, b.id)
        R.adicionar_item(env, ca.id, pizza.id)
        R.adicionar_item(env, cb.id, suco.id)
        assert MG.migrar_mesa(env, a.id, b.id, "trocar")[0] == "trocar"
        assert SL.comanda_aberta_da_mesa(env, a.id).id == cb.id and SL.comanda_aberta_da_mesa(env, b.id).id == ca.id
        assert env["rest.comanda"].browse([ca.id]).total == D("40.00") and env["rest.comanda"].browse([cb.id]).total == D("10.00")


def test_trocar_de_lugar_no_mapa_livres_e_ocupadas(make_env):
    with make_env("A") as env:
        a, b, c, pizza, _s = _cena(env, "5")
        assert MG.migrar_mesa(env, a.id, c.id)[0] == "lugar"                  # as duas livres: troca de lugar
        a2, c2 = env["rest.mesa"].browse([a.id]), env["rest.mesa"].browse([c.id])
        assert (a2.linha, a2.coluna) == (2, 1) and (c2.linha, c2.coluna) == (1, 1)
        SL.abrir_mesa(env, b.id)
        assert MG.migrar_mesa(env, b.id, a.id, "lugar")[0] == "lugar"          # ocupada também pode mudar de lugar


def test_dividir_a_conta_leva_so_os_itens_marcados(make_env):
    with make_env("A") as env:
        a, b, c, pizza, suco = _cena(env, "6")
        ca = SL.abrir_mesa(env, a.id)
        l1 = R.adicionar_item(env, ca.id, pizza.id, quantidade=1)
        l2 = R.adicionar_item(env, ca.id, suco.id, quantidade=2)
        novo = MG.mover_itens(env, ca.id, [l2.id], c.id)                      # destino livre: abre comanda
        assert novo.mesa_id == c.id
        assert env["rest.comanda"].browse([ca.id]).total == D("40.00") and env["rest.comanda"].browse([novo.id]).total == D("20.00")
        with pytest.raises(RestauranteErro, match="Marque os itens"):
            MG.mover_itens(env, ca.id, [], c.id)
        with pytest.raises(RestauranteErro, match="já estão nessa mesa"):
            MG.mover_itens(env, ca.id, [l1.id], a.id)


def test_erros_basicos(make_env):
    with make_env("A") as env:
        a, b, c, pizza, _s = _cena(env, "7")
        with pytest.raises(RestauranteErro, match="outra mesa"):
            MG.migrar_mesa(env, a.id, a.id)
        with pytest.raises(RestauranteErro, match="não tem comanda"):
            MG.migrar_mesa(env, a.id, b.id, "mover")
        SL.abrir_mesa(env, a.id)
        with pytest.raises(RestauranteErro, match="está livre"):
            MG.migrar_mesa(env, a.id, b.id, "juntar")


def test_telas_de_mover():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        c.post("/restaurante/mapa/gerar", data={"quantidade": 2, "prefixo": "ZM", "lugares": 2, "por_fileira": 2, "area": "", "nova_area": ""})
        h = c.get("/restaurante/mapa").text
        assert "/mover" in h
        import re

        mid = re.search(r"/restaurante/mapa/mesa/([0-9a-f-]{36})/mover", h)
        if mid:
            p = c.get(f"/restaurante/mapa/mesa/{mid.group(1)}/mover")
            assert p.status_code == 200 and "Mover" in p.text
        assert c.get("/restaurante/terminal/dados").status_code == 200
