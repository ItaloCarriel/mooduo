"""Conexões com o PostgreSQL, bootstrap do papel/banco e transações com contexto."""

from __future__ import annotations

import contextlib
import logging
import time
import uuid
from typing import Iterator

import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool

from .config import Settings, settings
from .orm.env import Environment

log = logging.getLogger("mooduo.db")
_pool: ConnectionPool | None = None
_node: tuple[uuid.UUID, str] | None = None


def wait_for_db(dsn: str, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while True:
        try:
            psycopg.connect(dsn, connect_timeout=3).close()
            return
        except psycopg.OperationalError:
            if time.time() > deadline:
                raise
            log.info("aguardando o PostgreSQL…")
            time.sleep(1.5)


def bootstrap(cfg: Settings = settings) -> None:
    """Cria o papel da aplicação (sem BYPASSRLS) e o banco, se não existirem.

    Só esta função usa a conexão de superusuário. Todo o resto — inclusive as
    migrações — roda como ``mooduo_app``, dono das tabelas; por isso as tabelas
    usam ``FORCE ROW LEVEL SECURITY``.
    """
    wait_for_db(cfg.admin_database_url)
    with psycopg.connect(cfg.admin_database_url, autocommit=True) as c:
        exists = c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (cfg.db_user,)).fetchone()
        stmt = "ALTER ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"
        if not exists:
            stmt = "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"
        c.execute(sql.SQL(stmt).format(sql.Identifier(cfg.db_user), sql.Literal(cfg.db_password)))
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (cfg.db_name,)).fetchone():
            c.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                sql.Identifier(cfg.db_name), sql.Identifier(cfg.db_user)))
            log.info("banco %s criado", cfg.db_name)
    with psycopg.connect(admin_dsn_for(cfg, cfg.db_name), autocommit=True) as c:
        repair_ownership(c, cfg.db_user)


def admin_dsn_for(cfg: Settings, dbname: str) -> str:
    """A URL de superusuário apontando para outro banco (troca só o nome do banco, mantém usuário/senha/host)."""
    from psycopg.conninfo import make_conninfo

    return make_conninfo(cfg.admin_database_url, dbname=dbname)


# Objetos do usuário (fora dos esquemas do sistema e que não pertencem a extensões): tabela, partição, visão,
# visão materializada, tabela externa e sequência.
_OBJETOS_DE_OUTRO_DONO = """
SELECT c.oid, c.relkind, n.nspname, c.relname
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
   AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%%'
   AND c.relowner <> (SELECT oid FROM pg_roles WHERE rolname = %s)
   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
 ORDER BY (c.relkind = 'S'), n.nspname, c.relname
"""
_ALTER = {"r": "TABLE", "p": "TABLE", "f": "FOREIGN TABLE", "v": "VIEW", "m": "MATERIALIZED VIEW", "S": "SEQUENCE"}


def repair_ownership(conn: psycopg.Connection, app_role: str) -> list[str]:
    """Garante que tudo o que o sistema usa no banco pertence ao papel da aplicação.

    O Mooduo inteiro roda como ``mooduo_app`` (dono das tabelas). Uma tabela criada pela conexão de superusuário —
    por exemplo um script de suporte que roda ``CREATE TABLE IF NOT EXISTS`` como ``postgres`` antes da migração, ou
    um ``psql -U postgres`` manual — fica com dono ``postgres`` e sem permissão para o app, e a tela quebra com
    ``permission denied for table ...`` (log 269). Aqui (a cada ``migrate``, com a conexão de superusuário):

    * passa para o papel da aplicação a posse de tabelas/visões/sequências de outro dono (as sequências das colunas
      vão junto com a tabela);
    * deixa privilégio padrão para o que o superusuário criar daqui em diante no esquema ``public``.

    Devolve a lista de objetos corrigidos (``"TABLE public.x"``).
    """
    me = conn.execute("SELECT current_user").fetchone()[0]
    if me == app_role:
        return []
    corrigidos: list[str] = []
    for oid, kind, schema, name in conn.execute(_OBJETOS_DE_OUTRO_DONO, (app_role,)).fetchall():
        tipo = _ALTER[kind]
        # sequência ligada a uma coluna já trocou de dono junto com a tabela
        owner = conn.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = %s", (oid,)).fetchone()
        if owner and owner[0] == app_role:
            continue
        conn.execute(sql.SQL("ALTER {} {}.{} OWNER TO {}").format(
            sql.SQL(tipo), sql.Identifier(schema), sql.Identifier(name), sql.Identifier(app_role)))
        corrigidos.append(f"{tipo} {schema}.{name}")
    if corrigidos:
        log.warning("posse corrigida para %s: %s", app_role, ", ".join(corrigidos))
    for alvo in ("TABLES", "SEQUENCES"):
        conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT ALL ON {} TO {}").format(
            sql.Identifier(me), sql.SQL(alvo), sql.Identifier(app_role)))
    return corrigidos


# Sem prepared statements no servidor: o Estúdio e a instalação de módulos alteram tabelas com o sistema no ar, e
# um plano guardado de "SELECT t.*" quebra com "cached plan must not change result type" (FeatureNotSupported).
CONN_KWARGS = {"autocommit": True, "prepare_threshold": None}


def connect(cfg: Settings = settings) -> psycopg.Connection:
    return psycopg.connect(cfg.app_dsn, **CONN_KWARGS)


def init_pool(cfg: Settings = settings) -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(cfg.app_dsn, min_size=1, max_size=10, kwargs=dict(CONN_KWARGS), open=True)
    return _pool


def close_pool() -> None:
    global _pool, _node
    if _pool is not None:
        _pool.close()
        _pool = None
    _node = None
    _codigo.clear()


BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_codigo: list = []          # cache do código de numeração do nó ([] = não lido)


def codigo_do_id(node_id: uuid.UUID) -> str:
    """Código de numeração padrão do nó: os últimos 20 bits do id (uuid7, parte aleatória) em base32.

    É o mesmo cálculo da migração mooduo_core/0017_no_codigo_numeracao.sql."""
    v = int(uuid.UUID(str(node_id)).hex[-5:], 16)
    return "".join(BASE32[(v >> s) & 31] for s in (15, 10, 5, 0))


def codigo_numeracao(conn: psycopg.Connection) -> str | None:
    """Código de 4 letras deste nó no número dos lançamentos (LCT/{no}/{ano}/…). ``None`` se o nó não tem."""
    if not _codigo:
        try:
            with conn.transaction():
                row = conn.execute("SELECT codigo_numeracao FROM core_node ORDER BY criado_em LIMIT 1").fetchone()
        except psycopg.errors.UndefinedColumn:
            row = None                                      # banco antes da migração 0017
        _codigo.append(row[0] if row else None)
    return _codigo[0]


def esquecer_codigo_numeracao() -> None:
    _codigo.clear()


def node_identity(conn: psycopg.Connection) -> tuple[uuid.UUID, str]:
    global _node
    if _node is None:
        row = conn.execute("SELECT id, tag FROM core_node ORDER BY criado_em LIMIT 1").fetchone()
        if row is None:
            raise RuntimeError("nó local não inicializado (rode o seed)")
        _node = (row[0], row[1])
    return _node


@contextlib.contextmanager
def env_transaction(
    conn: psycopg.Connection,
    *,
    user_id: uuid.UUID | None,
    company_id: uuid.UUID | None,
    company_ids,
) -> Iterator[Environment]:
    """Abre uma transação, aplica o contexto de empresas (SET LOCAL) e entrega o env."""
    from .orm.registry import env_close_hooks, env_open_hooks

    node_id, tag = node_identity(conn)
    with conn.transaction():
        for hook in env_open_hooks:
            hook(conn)
        env = Environment(conn, user_id=user_id, company_id=company_id, company_ids=company_ids,
                          node_id=node_id, node_tag=tag)
        env.apply_db_context()
        yield env
        for hook in env_close_hooks:
            hook(env)


@contextlib.contextmanager
def pooled_env(**kw) -> Iterator[Environment]:
    pool = init_pool()
    with pool.connection() as conn:
        with env_transaction(conn, **kw) as env:
            yield env
