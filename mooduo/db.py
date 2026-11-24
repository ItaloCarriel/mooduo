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
