"""Gerar várias mesas de uma vez."""

import pytest

from mooduo.addons.mooduo_pos_restaurant import salao as SL
from mooduo.addons.mooduo_pos_restaurant.servico import RestauranteErro


def test_gera_mesas_numeradas_posicionadas_e_com_qr(make_env):
    with make_env("A") as env:
        criadas = SL.gerar_mesas(env, 8, "Salao", lugares=6, por_fileira=3)
        assert [m.nome for m in criadas] == [f"Salao {i}" for i in range(1, 9)]
        assert all(m.lugares == 6 and m.token for m in criadas)
        pos = [(m.linha, m.coluna) for m in criadas]
        assert pos[:3] == [(pos[0][0], 1), (pos[0][0], 2), (pos[0][0], 3)] and pos[3][0] == pos[0][0] + 1
        assert len(set(pos)) == 8                                   # nenhuma em cima da outra
        mais = SL.gerar_mesas(env, 2, "Salao", lugares=2, por_fileira=3)
        assert [m.nome for m in mais] == ["Salao 9", "Salao 10"]    # continua a numeração
        mapa = {(x["linha"], x["coluna"]) for x in SL.mapa(env) if x["nome"].startswith("Salao ")}
        assert len(mapa) == 10


def test_limites_da_geracao(make_env):
    with make_env("A") as env:
        for q, l in ((0, 4), (101, 4), (3, 0), (3, 31)):
            with pytest.raises(RestauranteErro):
                SL.gerar_mesas(env, q, "X", lugares=l)


def test_botao_e_rota_no_mapa():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": "19980618"})
        h = c.get("/restaurante/mapa").text
        assert "dlg-gerar-mesas" in h and 'action="/restaurante/mapa/gerar"' in h
        r = c.post("/restaurante/mapa/gerar", data={"quantidade": 2, "prefixo": "ZT", "lugares": 2, "por_fileira": 2}, follow_redirects=False)
        assert r.status_code == 303
        assert "ZT 1" in c.get("/restaurante/mapa").text
