"""Fixtures: um banco PostgreSQL de teste, recriado a cada sessão.

Ordem de busca do servidor:
1. ``MOODUO_TEST_ADMIN_DATABASE_URL`` (ex.: o Postgres do docker compose);
2. pacote ``pgserver`` (PostgreSQL embutido, útil fora do Docker).
"""

from __future__ import annotations

import contextlib
import os
import sys
import urllib.parse
from typing import NoReturn

import pytest

# A14 do #361: nos testes, nada de pré-compressão do motor 3D em segundo plano (thread escrevendo no disco).
os.environ.setdefault("MOODUO_3D_SEM_PRE_COMPRESSAO", "1")

from tests._banco_teste import e_banco_de_teste, nome_banco_teste, papel_banco_teste


def _recusar(motivo: str) -> NoReturn:
    """Para a sessão com código 2 e só a mensagem. Durante a importação do conftest, ``pytest.exit`` (uma Exception)
    vira "ImportError while loading conftest" com código 4; SystemExit passa direto pelo pytest.
    Vale porque este conftest é carregado na partida (testpaths = tests); não chame fora da importação."""
    sys.stderr.write(f"ERRO: {motivo}\n")
    sys.stderr.flush()
    raise SystemExit(2)


# As duas travas rodam antes de qualquer conexão: banco só mooduo_test*, papel só de teste (nunca mooduo_app).
try:
    TEST_DB = nome_banco_teste()
    TEST_DB_USER, TEST_DB_PASSWORD = papel_banco_teste()
except RuntimeError as exc:
    _recusar(str(exc))


def _admin_url() -> str:
    url = os.environ.get("MOODUO_TEST_ADMIN_DATABASE_URL")
    if url:
        return url
    try:
        import pgserver  # type: ignore
    except ImportError:  # pragma: no cover
        _recusar("Defina MOODUO_TEST_ADMIN_DATABASE_URL ou instale 'pgserver'")
    srv = pgserver.get_server(os.environ.get("MOODUO_PGSERVER_DIR", "/tmp/mooduo_pgserver_test"), cleanup_mode=None)
    return srv.get_uri()


ADMIN_URL = _admin_url()
_parsed = urllib.parse.urlparse(ADMIN_URL)
_q = urllib.parse.parse_qs(_parsed.query)
os.environ["MOODUO_ADMIN_DATABASE_URL"] = ADMIN_URL
os.environ.setdefault("MOODUO_INSTALL_ALL", "1")          # nos testes os módulos sob demanda já vêm instalados
os.environ["MOODUO_DB_HOST"] = _q.get("host", [_parsed.hostname or "localhost"])[0]
os.environ["MOODUO_DB_PORT"] = str(_parsed.port or 5432)
os.environ["MOODUO_DB_NAME"] = TEST_DB
os.environ["MOODUO_DB_USER"] = TEST_DB_USER          # sobrescreve o MOODUO_DB_USER de produção do container
os.environ["MOODUO_DB_PASSWORD"] = TEST_DB_PASSWORD
os.environ["MOODUO_CLOUD_DB_NAME"] = TEST_DB + "_cloud"
os.environ.setdefault("MOODUO_CLOUD_DB_USER", "mooduo_cloud_test")
os.environ["MOODUO_SEED_DEMO"] = "1"
os.environ["MOODUO_DEMO_PASSWORD"] = "mooduo"          # os testes entram como ana/bruno/carla (em produção o seed gera outra)
os.environ["MOODUO_RELAY_INTERVAL_SECONDS"] = "0"
os.environ["MOODUO_SCHEDULER_INTERVAL_SECONDS"] = "0"
# Senha do Administrador só dos testes: descartável, nova a cada sessão (ou MOODUO_TEST_ADMIN_PASSWORD).
# O seed lê MOODUO_ADMIN_PASSWORD; os testes usam ``from mooduo.seed import ADMIN_PASSWORD``.
import secrets  # noqa: E402

os.environ["MOODUO_ADMIN_PASSWORD"] = os.environ.get("MOODUO_TEST_ADMIN_PASSWORD") or "teste-" + secrets.token_urlsafe(12)
# Logs dos testes numa pasta temporária (não suja ./logs do projeto)
import tempfile  # noqa: E402

os.environ["MOODUO_LOG_DIR"] = tempfile.mkdtemp(prefix="mooduo_test_logs_")
os.environ["PGTZ"] = "UTC"

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

from mooduo import db  # noqa: E402
from mooduo.config import settings  # noqa: E402


def _csrf_como_o_navegador() -> None:
    """O TestClient faz o que o /static/csrf.js faz no navegador: todo POST/PUT/PATCH/DELETE leva o cabeçalho
    X-CSRF-Token com o valor do cookie mooduo_csrf. Testes de CSRF desligam com ``client.sem_csrf_auto = True``."""
    from starlette.testclient import TestClient

    if getattr(TestClient, "_mooduo_csrf", False):
        return
    original = TestClient.request

    def request(self, method, url, *args, **kwargs):
        if method.upper() not in ("GET", "HEAD", "OPTIONS") and not getattr(self, "sem_csrf_auto", False):
            try:
                token = self.cookies.get("mooduo_csrf")
            except Exception:  # noqa: BLE001 — cookie repetido em domínios diferentes: segue sem cabeçalho
                token = None
            if token:
                headers = dict(kwargs.get("headers") or {})
                if not any(k.lower() == "x-csrf-token" for k in headers):
                    headers["X-CSRF-Token"] = token
                kwargs["headers"] = headers
        return original(self, method, url, *args, **kwargs)

    TestClient.request = request
    TestClient._mooduo_csrf = True


_csrf_como_o_navegador()


def _drop(name: str) -> None:
    if not e_banco_de_teste(name):
        raise RuntimeError(f"DROP DATABASE recusado em {name!r}: não é um banco de teste.")
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session", autouse=True)
def database():
    _drop(TEST_DB)
    _drop(TEST_DB + "_cloud")
    from mooduo.cli import migrate

    order = migrate()
    yield order
    db.close_pool()


@pytest.fixture()
def conn(database):
    c = db.connect(settings)
    yield c
    c.close()


@pytest.fixture()
def companies(conn) -> dict[str, "uuid.UUID"]:  # noqa: F821
    rows = conn.execute("SELECT id, nome_fantasia FROM core_company").fetchall()
    return {name.split(" ")[1]: cid for cid, name in rows}  # 'Empresa A · …' → 'A'


@pytest.fixture()
def make_env(conn, companies):
    """``with make_env("A", allowed="AB") as env:`` — transação sempre desfeita no final."""

    @contextlib.contextmanager
    def _make(active: str | None, allowed: str = "", *, rollback: bool = True):
        allowed = allowed or (active or "")
        cids = [companies[k] for k in allowed]
        node_id, tag = db.node_identity(conn)
        from mooduo.orm import Environment

        with conn.transaction(force_rollback=rollback):
            env = Environment(conn, user_id=None, company_id=companies[active] if active else None,
                              company_ids=cids, node_id=node_id, node_tag=tag)
            env.apply_db_context()
            yield env

    return _make


@pytest.fixture(autouse=True)
def _limite_de_login_zerado():
    """O limite de tentativas de login vive na memória do processo: cada teste começa do zero."""
    from mooduo.web import limite_login

    limite_login.zerar()
    yield


@pytest.fixture(scope="session", autouse=True)
def _hoje_da_matriz_fiscal():
    """Ensaio de virada do PL_010i (NT 2026.005, Etapa 1): ``MOODUO_TESTE_HOJE=2026-12-14`` fixa o "agora" da matriz de
    versões fiscal (``pacote_vigente`` sem data e o momento da transmissão) na suíte inteira. Sem a variável, nada muda.

    Troca só ``matriz.agora`` por uma função que devolve o dia pedido às 12h (fora da janela de virada), no fuso
    pedido (o ``datetime`` global, usado pelo resto do sistema e pelo psycopg, não é tocado). Rode a suíte fiscal com
    13/12 e com 14/12 (ver docs/fiscal/ETAPA1_PL010I.md)."""
    valor = os.environ.get("MOODUO_TESTE_HOJE", "").strip()
    if not valor:
        yield
        return
    import datetime as _dt

    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz as _matriz

    dia = _dt.date.fromisoformat(valor)

    def _agora(fuso=None):
        return _dt.datetime.combine(dia, _dt.time(12), fuso or _matriz.fuso_padrao())

    mp = pytest.MonkeyPatch()
    mp.setattr(_matriz, "agora", _agora)
    _matriz._carregar.cache_clear()
    print(f"\n[ensaio de virada] matriz fiscal com hoje = {dia:%d/%m/%Y}")
    try:
        yield
    finally:
        mp.undo()
        _matriz._carregar.cache_clear()
