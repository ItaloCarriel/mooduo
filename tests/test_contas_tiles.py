"""Tiles A Pagar e A Receber na tela inicial (módulo opcional mooduo_contas).

Os tiles só levam às listas do Financeiro (``/financeiro/lancamentos?f=contas_pagar`` e ``?f=contas_receber``). Aparecem
com o módulo e o Financeiro instalados, o módulo ligado para a empresa (Módulos por empresa) e o acesso ao Financeiro.
Sem eles, nem aparecem (não viram "Em breve")."""

from __future__ import annotations

import contextlib
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

MODULO = "mooduo_contas"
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


@contextlib.contextmanager
def _modulo_na_empresa(ligado: bool):
    """Liga ou desliga o módulo em todas as empresas (core_company_module) e desfaz no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        antes = conn.execute("SELECT company_id, ativo, origem FROM core_company_module WHERE module = %s", (MODULO,)).fetchall()
        with conn.transaction():
            for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
                conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                                ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""", (cid, MODULO, ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE module = %s", (MODULO,))
                for cid, ativo, origem in antes:
                    conn.execute("INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,%s)",
                                 (cid, MODULO, ativo, origem))
        SEG.limpar_cache()


@pytest.fixture()
def contas_ligado():
    with _modulo_na_empresa(True):
        yield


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


def test_registro_do_modulo_e_dos_tiles():
    A = _web()
    assert MODULO in SEG.OPCIONAIS and SEG.validar_mapa() == []
    assert SEG.OPCIONAIS[MODULO].get("so_a_mao") is True           # empresa não configurada não ganha os tiles
    assert SEG.ligado_sem_configuracao(MODULO, {MODULO}) is False
    for chave, href in TILES.items():
        app = next(a for a in A.APPS if a["key"] == chave)
        assert app["module"] == MODULO and app["href"] == href
        assert app["exige"] == (MODULO, "mooduo_financeiro") and app["acesso_de"] == "financeiro"
        assert "prefixes" not in app                                # não toma a página do Financeiro
    assert [a["key"] for a in A.APPS].index("a_pagar") == [a["key"] for a in A.APPS].index("financeiro") + 1


def test_tiles_aparecem_com_modulo_ligado_e_levam_as_listas_do_financeiro(web, contas_ligado):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    html = web.get("/").text
    for chave, href in TILES.items():
        assert _href_do_tile(html, chave) == href, chave
    assert "<span class=\"o-caption\">A Pagar</span>" in html and "<span class=\"o-caption\">A Receber</span>" in html
    chaves = _chaves_da_home(html)
    i = chaves.index("financeiro")
    assert chaves[i + 1:i + 3] == ["a_pagar", "a_receber"]          # logo depois do Financeiro
    assert web.get(TILES["a_pagar"]).status_code == 200              # a lista existe
    assert web.get(TILES["a_receber"]).status_code == 200


def test_sem_o_modulo_instalado_nao_mostra_nem_em_breve(web, contas_ligado, monkeypatch):
    A = _web()
    real = A.installed_modules
    monkeypatch.setattr(A, "installed_modules", lambda conn: real(conn) - {MODULO})
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    html = web.get("/").text
    assert 'data-app="a_pagar"' not in html and 'data-app="a_receber"' not in html
    assert 'data-app="financeiro"' in html                           # o resto da grade segue igual


def test_sem_o_financeiro_instalado_nao_mostra(web, contas_ligado, monkeypatch):
    A = _web()
    real = A.installed_modules
    monkeypatch.setattr(A, "installed_modules", lambda conn: real(conn) - {"mooduo_financeiro"})
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    html = web.get("/").text
    assert 'data-app="a_pagar"' not in html and 'data-app="a_receber"' not in html


def test_empresa_sem_o_modulo_nao_ve(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    with _modulo_na_empresa(False):
        html = web.get("/").text
        assert 'data-app="a_pagar"' not in html and 'data-app="a_receber"' not in html
    with _modulo_na_empresa(True):
        assert _href_do_tile(web.get("/").text, "a_pagar") == TILES["a_pagar"]


def test_usuario_sem_acesso_ao_financeiro_nao_ve_os_tiles(contas_ligado, financeiro_da_ana):
    with TestClient(_web().app) as ana:
        assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
        financeiro_da_ana(True)
        com = ana.get("/").text
        assert _href_do_tile(com, "a_pagar") == TILES["a_pagar"] and _href_do_tile(com, "a_receber") == TILES["a_receber"]
        financeiro_da_ana(False)
        sem = ana.get("/").text
        assert 'data-app="financeiro"' not in sem
        assert 'data-app="a_pagar"' not in sem and 'data-app="a_receber"' not in sem
