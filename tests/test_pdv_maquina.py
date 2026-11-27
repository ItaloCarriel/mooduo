"""Cadastro do caixa: os dados da máquina (nome, MAC, IP local, identificador) chegam pelo programa local."""

from __future__ import annotations

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_pos_base import terminal as T
from mooduo.web.app import app

from tests.test_pdv_caixas_web import _empresa_do_admin, _entrar


def test_computador_grava_os_dados_da_maquina_e_ganha_o_nome_real(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    with TestClient(app) as c:
        _entrar(c)
        assert c.get("/pdv").status_code == 200                       # registra este computador
        r = c.post("/pdv/terminal/maquina", json={"computador": "CAIXA-BALCAO-01", "mac": "c4-0f-08-c8-3d-a8",
                                                  "ips": ["192.168.100.21"], "dispositivo": "299038ef-guid"})
        assert r.status_code == 200 and r.json()["ok"] is True
        with make_env(chave) as env:
            t = T.achar_terminal(env, c.cookies.get(T.COOKIE))
            assert (t.computador, t.mac, t.ip_local, t.dispositivo) == ("CAIXA-BALCAO-01", "C4:0F:08:C8:3D:A8",
                                                                      "192.168.100.21", "299038ef-guid")
            assert t.nome == "CAIXA-BALCAO-01"                       # o nome padrão "Computador N" vira o nome real
        tela = c.get("/pdv/terminais")
        assert "CAIXA-BALCAO-01" in tela.text and "C4:0F:08:C8:3D:A8" in tela.text
        with make_env(chave, rollback=False) as env:
            env.conn.execute("DELETE FROM pos_terminal WHERE computador = 'CAIXA-BALCAO-01'")


def test_mac_invalido_nao_e_gravado_e_sem_registro_responde_404(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    with TestClient(app) as c:
        _entrar(c)
        assert c.post("/pdv/terminal/maquina", json={"computador": "X"}).status_code == 404   # ainda sem cookie do PDV
        c.get("/pdv")
        c.post("/pdv/terminal/maquina", json={"computador": "CAIXA-MAC-RUIM", "mac": "nao-e-mac"})
        with make_env(chave) as env:
            t = T.achar_terminal(env, c.cookies.get(T.COOKIE))
            assert t.computador == "CAIXA-MAC-RUIM" and t.mac is None
        with make_env(chave, rollback=False) as env:
            env.conn.execute("DELETE FROM pos_terminal WHERE computador = 'CAIXA-MAC-RUIM'")
