"""Apps como no Odoo: módulo sob demanda só existe depois de instalado; instalar traz as dependências; desinstalar guarda os dados."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import pytest

from mooduo import db
from mooduo.config import settings
from mooduo.modules import installer as IN
from mooduo.modules.manifest import load_manifests


def _estado(conn, nome):
    r = conn.execute("SELECT state FROM mooduo_module_state WHERE name = %s", (nome,)).fetchone()
    return r[0] if r else None


def test_modulos_sob_demanda_estao_marcados():
    m = load_manifests(settings.addons_path)
    assert m["mooduo_service"].on_demand and m["mooduo_pos_restaurant"].on_demand and m["mooduo_frete"].on_demand
    assert not m["mooduo_core"].on_demand and not m["mooduo_catalogo"].on_demand       # a base nunca é sob demanda


def test_instalar_traz_dependencias_e_desinstalar_guarda_os_dados(conn, monkeypatch):
    monkeypatch.setattr(IN, "import_models", lambda nomes: None)
    with conn.transaction(force_rollback=True):
        for n in ("mooduo_food99", "mooduo_pos_restaurant", "mooduo_service", "mooduo_frete"):  # começa do zero
            conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = %s", (n,))
        # o que o clique em Instalar traria: só o módulo (a base já está instalada)
        assert IN.a_instalar(conn, settings.addons_path, "mooduo_pos_restaurant") == ["mooduo_pos_restaurant"]
        feitos = IN.instalar_modulo(conn, settings.addons_path, "mooduo_pos_restaurant")
        assert feitos == ["mooduo_pos_restaurant"] and _estado(conn, "mooduo_pos_restaurant") == "installed"
        assert IN.a_instalar(conn, settings.addons_path, "mooduo_pos_restaurant") == []     # repetir não faz nada
        # o frete depende de módulos sob demanda? depende só de base: instala sozinho
        assert "mooduo_frete" in IN.a_instalar(conn, settings.addons_path, "mooduo_frete")
        # desinstalar: sai o módulo, a tabela e os dados continuam lá
        existe_antes = conn.execute("SELECT to_regclass('rest_mesa') IS NOT NULL").fetchone()[0]
        assert IN.desinstalar_modulo(conn, settings.addons_path, "mooduo_pos_restaurant") == ["mooduo_pos_restaurant"]
        assert _estado(conn, "mooduo_pos_restaurant") == "uninstalled"
        assert conn.execute("SELECT to_regclass('rest_mesa') IS NOT NULL").fetchone()[0] == existe_antes


def test_99food_depende_do_restaurante_e_sai_antes_dele(conn, monkeypatch):
    monkeypatch.setattr(IN, "import_models", lambda nomes: None)
    restaurante, food99 = "mooduo_pos_restaurant", "mooduo_food99"
    with conn.transaction(force_rollback=True):
        conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name IN (%s, %s)", (food99, restaurante))
        assert IN.a_instalar(conn, settings.addons_path, food99) == [restaurante, food99]
        assert IN.instalar_modulo(conn, settings.addons_path, food99) == [restaurante, food99]
        assert _estado(conn, restaurante) == _estado(conn, food99) == "installed"

        assert IN.a_desinstalar(conn, settings.addons_path, food99) == [food99]
        assert IN.a_desinstalar(conn, settings.addons_path, restaurante) == [food99, restaurante]
        assert IN.desinstalar_modulo(conn, settings.addons_path, restaurante) == [food99, restaurante]
        assert _estado(conn, restaurante) == _estado(conn, food99) == "uninstalled"
        assert conn.execute("SELECT to_regclass('rest_mesa') IS NOT NULL").fetchone()[0]


def test_base_do_sistema_nao_se_desinstala(conn):
    with pytest.raises(ValueError, match="base do sistema"):
        IN.a_desinstalar(conn, settings.addons_path, "mooduo_catalogo")


def test_pdv_de_varejo_instala_a_base_junto(conn, monkeypatch):
    monkeypatch.setattr(IN, "import_models", lambda nomes: None)
    with conn.transaction(force_rollback=True):
        conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name IN ('mooduo_pos_retail', 'mooduo_pos_base')")
        assert IN.a_instalar(conn, settings.addons_path, "mooduo_pos_retail") == ["mooduo_pos_base", "mooduo_pos_retail"]


def test_rotas_do_modulo_so_respondem_se_instalado(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert c.get("/restaurante/painel").status_code == 200
        antes = set(W._modulos_ativos or set())
        # Isola a guarda do refresh periódico que relê o banco (onde o
        # módulo continua instalado). Não depende da velocidade do CI.
        with monkeypatch.context() as m:
            m.setattr(W, "_ativos_lidos_em", [float("inf")])
            m.setattr(W, "_modulos_ativos", antes - {"mooduo_pos_restaurant"})
            assert c.get("/restaurante/painel").status_code == 404
        assert c.get("/restaurante/painel").status_code == 200


def test_refresh_periodico_recarrega_estado_do_modulo(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from starlette.responses import Response
    from mooduo.web import app as W

    restaurante = "mooduo_pos_restaurant"
    tempo = [10.0]
    ativos = [{restaurante}]
    carregados = []
    monkeypatch.setattr(W, "_modulos_ativos", {restaurante})
    monkeypatch.setattr(W, "_ativos_lidos_em", [tempo[0]])
    monkeypatch.setattr(W, "time", SimpleNamespace(monotonic=lambda: tempo[0]))

    def refresh():
        W._modulos_ativos = set(ativos[0])
        return W._modulos_ativos

    monkeypatch.setattr(W, "atualizar_modulos_ativos", refresh)
    monkeypatch.setattr(W, "carregar_rotas", carregados.append)

    async def call_next(request):
        return Response(status_code=200)

    req = SimpleNamespace(url=SimpleNamespace(path="/restaurante/painel"))

    def status():
        return asyncio.run(W._modulo_fora_do_ar(req, call_next)).status_code

    assert status() == 200
    ativos[0] = set()
    tempo[0] = 14.9
    assert status() == 200  # cache ainda válido
    tempo[0] = 15.1
    assert status() == 404  # desinstalação observada
    ativos[0] = {restaurante}
    tempo[0] = 21.0
    assert status() == 200
    assert carregados == [restaurante]


def test_tela_de_apps_mostra_instalar_e_desinstalar():
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        h = c.get("/modulos?q=restaurante").text
        assert "/modulos/mooduo_pos_restaurant/desinstalar" in h            # instalado e sob demanda: dá para desinstalar
        antes = set(W._modulos_ativos or set())
        r = c.post("/modulos/mooduo_catalogo/desinstalar", follow_redirects=False)
        assert r.status_code == 303                                        # recusado com aviso: base não sai
        with db.init_pool().connection() as conn:
            assert _estado(conn, "mooduo_catalogo") == "installed"
        assert set(W._modulos_ativos or set()) == antes
