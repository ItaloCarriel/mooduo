"""Gerar várias mesas de uma vez."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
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
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        h = c.get("/restaurante/mapa").text
        assert "dlg-gerar-mesas" in h and 'action="/restaurante/mapa/gerar"' in h
        r = c.post("/restaurante/mapa/gerar", data={"quantidade": 2, "prefixo": "ZT", "lugares": 2, "por_fileira": 2}, follow_redirects=False)
        assert r.status_code == 303
        assert "ZT 1" in c.get("/restaurante/mapa").text


def test_gerar_mesas_numa_area_nova_e_numa_existente(make_env):
    with make_env("A") as env:
        a = SL.gerar_mesas(env, 4, "Mesa", lugares=4, por_fileira=2, nova_area="Varanda")
        assert {m.area_id for m in a} and len({m.area_id for m in a}) == 1
        varanda = a[0].area_id
        assert env["rest.area"].browse([varanda]).nome == "Varanda"
        b = SL.gerar_mesas(env, 2, "Mesa", lugares=2, por_fileira=2, area_id=varanda)
        assert [m.nome for m in b] == ["Mesa 5", "Mesa 6"]
        assert (b[0].linha, b[0].coluna) == (3, 1)                        # logo abaixo das 4 mesas, dentro da própria área
        c = SL.gerar_mesas(env, 2, "Ext", lugares=6, por_fileira=2, nova_area="Área externa")
        assert (c[0].linha, c[0].coluna) == (1, 1)                        # cada área tem a sua grade
        assert SL.gerar_mesas(env, 1, "Reuso", nova_area="Varanda")[0].area_id == varanda      # mesmo nome: reaproveita a área
        grupos = {g["nome"]: g for g in SL.mapa_por_area(env)}
        assert len(grupos["Varanda"]["mesas"]) == 7 and len(grupos["Área externa"]["mesas"]) == 2


def test_mapa_sem_area_nenhuma_nao_mostra_titulo(make_env):
    with make_env("A") as env:
        env["rest.mesa"].create({"nome": "SA1", "lugares": 2})
        g = SL.mapa_por_area(env)
        assert len(g) == 1 and g[0]["nome"] is None and any(m["nome"] == "SA1" for m in g[0]["mesas"])
        env["rest.area"].create({"nome": "Salão"})
        nomes = [x["nome"] for x in SL.mapa_por_area(env)]
        assert nomes == ["Salão", "Sem área"]                             # a mesa solta aparece à parte


def test_tela_gera_em_area_nova():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert 'name="area"' in c.get("/restaurante/mapa").text
        r = c.post("/restaurante/mapa/gerar", data={"quantidade": 2, "prefixo": "ZA", "lugares": 2, "por_fileira": 2,
                                                    "area": "__nova", "nova_area": "Mezanino ZA"}, follow_redirects=False)
        assert r.status_code == 303
        h = c.get("/restaurante/mapa").text
        assert "Mezanino ZA" in h and "ZA 1" in h
        assert c.get("/restaurante/areas").status_code == 200 and c.get("/restaurante/areas/novo").status_code == 200

