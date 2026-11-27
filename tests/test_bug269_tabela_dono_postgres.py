"""Bug log 269: ``permission denied for table ...`` em /cadastros/etiquetas.

Tabela criada pela conexão de superusuário (script de suporte ou ``psql -U postgres``) ficava com dono ``postgres`` e sem
permissão para o papel do app (caso real: ``fiscal_ncm_pesquisa``, criada pelo ``scripts/tributacao_lote.py``). O
``bootstrap`` (que roda em todo ``migrate``) agora devolve a posse ao app e deixa privilégio padrão para o que o
superusuário criar depois.
"""

from __future__ import annotations

import psycopg
import pytest

from mooduo import db
from mooduo.config import settings


def _admin():
    return psycopg.connect(db.admin_dsn_for(settings, settings.db_name), autocommit=True)


def _dono(c, nome):
    return c.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = %s::regclass", (nome,)).fetchone()[0]


@pytest.fixture()
def admin(database):
    c = _admin()
    yield c
    c.execute("DROP VIEW IF EXISTS bug269_visao")
    c.execute("DROP TABLE IF EXISTS bug269_tabela, bug269_depois CASCADE")
    c.execute("DROP SEQUENCE IF EXISTS bug269_seq")
    db.repair_ownership(c, settings.db_user)          # devolve o privilégio padrão que o primeiro teste tira
    c.close()


def test_tabela_criada_pelo_superusuario_volta_para_o_app(admin, conn):
    admin.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM " + settings.db_user)
    admin.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM " + settings.db_user)
    admin.execute("CREATE TABLE bug269_tabela (id serial PRIMARY KEY, nome text)")
    admin.execute("CREATE VIEW bug269_visao AS SELECT * FROM bug269_tabela")
    admin.execute("CREATE SEQUENCE bug269_seq")
    assert _dono(admin, "bug269_tabela") != settings.db_user
    # reproduz o bug: o app não lê a tabela
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT count(*) FROM bug269_tabela")

    corrigidos = db.repair_ownership(admin, settings.db_user)

    assert "TABLE public.bug269_tabela" in corrigidos
    assert "VIEW public.bug269_visao" in corrigidos
    assert "SEQUENCE public.bug269_seq" in corrigidos
    for nome in ("bug269_tabela", "bug269_visao", "bug269_seq", "bug269_tabela_id_seq"):
        assert _dono(admin, nome) == settings.db_user
    conn.execute("INSERT INTO bug269_tabela (nome) VALUES ('ok')")
    assert conn.execute("SELECT count(*) FROM bug269_visao").fetchone()[0] == 1
    assert conn.execute("SELECT nextval('bug269_seq')").fetchone()[0] == 1
    # rodar de novo não tem o que corrigir
    assert db.repair_ownership(admin, settings.db_user) == []


def test_privilegio_padrao_para_o_que_o_superusuario_criar_depois(admin, conn):
    db.repair_ownership(admin, settings.db_user)
    admin.execute("CREATE TABLE bug269_depois (id serial PRIMARY KEY)")
    conn.execute("INSERT INTO bug269_depois DEFAULT VALUES")
    assert conn.execute("SELECT count(*) FROM bug269_depois").fetchone()[0] == 1


def test_bootstrap_corrige_a_posse(admin, conn):
    admin.execute("CREATE TABLE bug269_tabela (id int)")
    db.bootstrap(settings)
    assert _dono(admin, "bug269_tabela") == settings.db_user
    assert conn.execute("SELECT count(*) FROM bug269_tabela").fetchone()[0] == 0


def test_todas_as_tabelas_do_sistema_sao_do_app(admin):
    outros = admin.execute(db._OBJETOS_DE_OUTRO_DONO, (settings.db_user,)).fetchall()
    assert outros == []


def test_script_de_tributacao_cria_a_tabela_como_o_app(admin, monkeypatch):
    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "scripts/tributacao_lote.py"
    spec = importlib.util.spec_from_file_location("tributacao_lote_bug269", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("MOODUO_DB_USER", settings.db_user)
    # simula a instalação antiga: tabela criada como superusuário
    admin.execute("ALTER TABLE fiscal_ncm_pesquisa OWNER TO " + admin.execute("SELECT current_user").fetchone()[0])
    try:
        mod._garantir_tabela(admin)
        assert _dono(admin, "fiscal_ncm_pesquisa") == settings.db_user
        admin.execute("DROP TABLE fiscal_ncm_pesquisa")
        mod._garantir_tabela(admin)              # sem a tabela: cria já com dono = app
        assert _dono(admin, "fiscal_ncm_pesquisa") == settings.db_user
    finally:
        admin.execute("ALTER TABLE IF EXISTS fiscal_ncm_pesquisa OWNER TO " + settings.db_user)
