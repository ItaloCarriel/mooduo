"""Tiles A Pagar e A Receber na tela inicial (nativos, sem módulo opcional).

Os tiles só levam às listas do Financeiro (``/financeiro/lancamentos?f=contas_pagar`` e ``?f=contas_receber``). Aparecem
para quem tem acesso ao Financeiro (grupo do Financeiro) e para ninguém mais. Dependem só do ``mooduo_financeiro``, que é
módulo base (instalado em toda empresa): não há módulo opcional para ligar nem instalar. O antigo ``mooduo_contas`` não
existe mais; um registro órfão dele no banco (instalado por engano em produção) não afeta os tiles."""

from __future__ import annotations

import contextlib
import importlib.util
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

TILES = {"a_pagar": "/financeiro/lancamentos?f=contas_pagar", "a_receber": "/financeiro/lancamentos?f=contas_receber"}


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _chaves_da_home(html: str) -> list[str]:
    grade = html.split('class="o-apps"', 1)[1]
    return re.findall(r'data-app="([a-z_]+)"', grade)


def _href_do_tile(html: str, chave: str) -> str | None:
    m = re.search(r'<a class="o-app[^"]*" href="([^"]+)" data-app="%s"' % chave, html)
    return m.group(1) if m else None


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


@pytest.fixture()
def financeiro_da_ana():
    """Põe a Ana num grupo de Financeiro (o primeiro que existir) e tira dos demais; devolve os grupos no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        antes = [r[0] for r in conn.execute("""SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s
                                              AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))]
        grupo = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'financeiro' AND ativo ORDER BY nome LIMIT 1").fetchone()
    if grupo is None:
        pytest.skip("sem grupo de acesso do Financeiro no banco de teste")

    def trocar(com_grupo: bool):
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id = %s
                                AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))
                if com_grupo:
                    conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s, %s)", (uid, grupo[0]))

    trocar(True)
    yield trocar
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id = %s
                            AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))
            for gid in antes:
                conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s, %s)", (uid, gid))


@contextlib.contextmanager
def _instalados(alterar):
    """Troca o conjunto de módulos instalados que a home enxerga (sem tocar no banco)."""
    A = _web()
    real = A.installed_modules
    A.installed_modules = lambda conn: alterar(real(conn))
    try:
        yield
    finally:
        A.installed_modules = real


def test_tiles_sao_nativos_e_dependem_so_do_financeiro():
    A = _web()
    assert "mooduo_contas" not in SEG.OPCIONAIS and SEG.validar_mapa() == []
    assert importlib.util.find_spec("mooduo.addons.mooduo_contas") is None      # o módulo foi removido
    assert "mooduo_financeiro" in SEG.BASE                                       # base: instalado em toda empresa
    for chave, href in TILES.items():
        app = next(a for a in A.APPS if a["key"] == chave)
        assert app["module"] == "mooduo_financeiro" and app["href"] == href
        assert app["acesso_de"] == "financeiro"
        assert "exige" not in app and "so_a_mao" not in app and "prefixes" not in app   # não toma a página do Financeiro
    chaves = [a["key"] for a in A.APPS]
    assert chaves.index("a_pagar") == chaves.index("financeiro") + 1
    assert chaves.index("a_receber") == chaves.index("a_pagar") + 1


def test_tiles_aparecem_com_o_financeiro_e_levam_as_listas(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    html = web.get("/").text
    for chave, href in TILES.items():
        assert _href_do_tile(html, chave) == href, chave
    assert '<span class="o-caption">A Pagar</span>' in html and '<span class="o-caption">A Receber</span>' in html
    chaves = _chaves_da_home(html)
    i = chaves.index("financeiro")
    assert chaves[i + 1:i + 3] == ["a_pagar", "a_receber"]          # logo depois do Financeiro
    assert web.get(TILES["a_pagar"]).status_code == 200              # a lista existe
    assert web.get(TILES["a_receber"]).status_code == 200


def test_tiles_nao_dependem_de_modulo_opcional(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    # empresa sem registro do mooduo_contas (o módulo não existe mais) e banco com o registro órfão de produção
    for mexer in (lambda s: s - {"mooduo_contas"}, lambda s: s | {"mooduo_contas"}):
        with _instalados(mexer):
            html = web.get("/").text
            for chave, href in TILES.items():
                assert _href_do_tile(html, chave) == href, chave    # tile pronto, não "Em breve"


def test_sem_o_financeiro_instalado_o_tile_nao_leva_a_lista(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    with _instalados(lambda s: s - {"mooduo_financeiro"}):
        html = web.get("/").text
        for chave in TILES:
            assert _href_do_tile(html, chave) != TILES[chave], chave   # sem o módulo, vira "Em breve" como o Financeiro


def test_usuario_sem_acesso_ao_financeiro_nao_ve_os_tiles(financeiro_da_ana):
    with TestClient(_web().app) as ana:
        assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
        financeiro_da_ana(True)
        com = ana.get("/").text
        assert _href_do_tile(com, "a_pagar") == TILES["a_pagar"] and _href_do_tile(com, "a_receber") == TILES["a_receber"]
        financeiro_da_ana(False)
        sem = ana.get("/").text
        assert 'data-app="financeiro"' not in sem
        assert 'data-app="a_pagar"' not in sem and 'data-app="a_receber"' not in sem
