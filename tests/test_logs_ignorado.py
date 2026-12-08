"""Logs de erro: situação "ignorado" (decisão do dono, 24/11/2026).

nova = pendente de revisão · corrigida = consertado (se voltar, reaparece como nova)
ignorado = não é bug; 4xx entra assim automaticamente (menos link quebrado dentro do Mooduo) e repetições somam nele."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo import applog
from mooduo.web.errors import situacao_4xx

MIGRACAO = Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_core/migrations/0011_log_erro_ignorado.sql"


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _rows(conn, like: str):
    return conn.execute("SELECT id, situacao, ocorrencias, corrigida_por, nivel FROM mooduo_log_erro "
                        "WHERE mensagem LIKE %s ORDER BY id", (like,)).fetchall()


def _login_admin(web):
    for senha in (ADMIN_PASSWORD, "mooduo"):           # a senha do admin de teste mudou entre versões do seed
        web.post("/login", data={"login": "admin", "senha": senha})
        if web.get("/configuracoes/tecnico/logs", follow_redirects=False).status_code == 200:
            return
    pytest.skip("admin de teste sem acesso aos Logs de erro")


# ---------------------------------------------------------------- regra automática dos 4xx
def test_situacao_4xx():
    host = "localhost:8180"
    assert situacao_4xx(404, {"path": "/x", "host": host, "referer": None}) == "ignorado"          # digitado/robô
    assert situacao_4xx(404, {"path": "/x", "host": host, "referer": "https://google.com/"}) == "ignorado"
    assert situacao_4xx(404, {"path": "/x", "host": host, "referer": "http://localhost:8180/menu"}) == "nova"
    assert situacao_4xx(405, {"path": "/x", "host": host, "referer": "http://localhost:8180/y"}) == "nova"
    assert situacao_4xx(404, {"path": "/x", "host": host, "referer": "http://localhost:8180/x"}) == "ignorado"  # F5
    assert situacao_4xx(422, {"path": "/x", "host": host, "referer": "http://localhost:8180/y"}) == "ignorado"


def test_404_digitado_entra_ignorado_e_link_quebrado_do_mooduo_entra_novo(web, conn):
    marca = uuid.uuid4().hex[:8]
    web.get(f"/nao-existe-digitado-{marca}")
    web.get(f"/nao-existe-digitado-{marca}")
    rows = _rows(conn, f"HTTP 404 em /nao-existe-digitado-{marca}")
    assert [(r[1], r[2]) for r in rows] == [("ignorado", 2)]                 # soma, não abre outro
    assert rows[0][3] == "automático" and rows[0][4] == "warning"
    web.get(f"/nao-existe-link-{marca}", headers={"referer": "http://testserver/configuracoes"})
    assert [r[1] for r in _rows(conn, f"HTTP 404 em /nao-existe-link-{marca}")] == ["nova"]


def test_dado_invalido_recusado_na_tela_entra_ignorado_e_erro_de_programacao_nao():
    from mooduo.orm.domain import DomainError
    from mooduo.web.errors import _dado_invalido

    assert _dado_invalido(ValueError("Placa inválida."))
    assert not _dado_invalido(DomainError("filtro inválido"))
    assert not _dado_invalido(PermissionError("sem acesso"))
    assert not _dado_invalido(RuntimeError("bug"))


def _violacao(conn, ddl: str):
    import psycopg

    conn.execute(ddl)
    try:
        with conn.transaction():
            conn.execute("INSERT INTO t_log454 VALUES ('1')")
            conn.execute("INSERT INTO t_log454 VALUES ('1')")
    except psycopg.errors.UniqueViolation as exc:
        return exc
    finally:
        conn.execute("DROP TABLE IF EXISTS t_log454")
    raise AssertionError("o banco não recusou a duplicidade")


def test_duplicidade_que_a_tela_explica_entra_ignorado_e_restricao_sem_mensagem_nao(conn):
    """Log 454: "Já existe um cliente com esse CPF/CNPJ" (core_parceiro_doc) é recusa do usuário, não bug."""
    from mooduo.web.errors import _dado_invalido

    conhecida = _violacao(conn, "CREATE TEMP TABLE t_log454 (doc text CONSTRAINT t_log454_parceiro_doc UNIQUE)")
    assert _dado_invalido(conhecida)
    generica = _violacao(conn, "CREATE TEMP TABLE t_log454 (doc text CONSTRAINT t_log454_outra_key UNIQUE)")
    assert not _dado_invalido(generica)


def test_erro_igual_a_um_ignorado_soma_no_ignorado(conn):
    msg = f"aviso conhecido {uuid.uuid4().hex[:6]}"
    eid = applog.record_error(origem="client", mensagem=msg, caminho="/ign", conn=conn)
    conn.execute("UPDATE mooduo_log_erro SET situacao='ignorado' WHERE id=%s", (eid,))
    applog.record_error(origem="client", mensagem=msg, caminho="/ign", conn=conn)
    assert [(r[1], r[2]) for r in _rows(conn, msg)] == [("ignorado", 2)]
    # corrigida continua como antes: se voltar, reaparece como nova
    msg2 = f"bug consertado {uuid.uuid4().hex[:6]}"
    eid2 = applog.record_error(origem="client", mensagem=msg2, caminho="/c", conn=conn)
    conn.execute("UPDATE mooduo_log_erro SET situacao='corrigida' WHERE id=%s", (eid2,))
    applog.record_error(origem="client", mensagem=msg2, caminho="/c", conn=conn)
    assert [r[1] for r in _rows(conn, msg2)] == ["corrigida", "nova"]


def test_banco_aceita_ignorado_e_recusa_situacao_desconhecida(conn):
    eid = applog.record_error(origem="server", mensagem=f"check {uuid.uuid4().hex[:6]}", conn=conn)
    conn.execute("UPDATE mooduo_log_erro SET situacao='ignorado' WHERE id=%s", (eid,))
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            conn.execute("UPDATE mooduo_log_erro SET situacao='talvez' WHERE id=%s", (eid,))


def test_migracao_move_corrigida_com_nota_ignorado(conn):
    a = applog.record_error(origem="server", mensagem=f"mig a {uuid.uuid4().hex[:6]}", conn=conn)
    b = applog.record_error(origem="server", mensagem=f"mig b {uuid.uuid4().hex[:6]}", conn=conn)
    conn.execute("UPDATE mooduo_log_erro SET situacao='corrigida', corrigida_por='ignorado – 404 legítimo' WHERE id=%s", (a,))
    conn.execute("UPDATE mooduo_log_erro SET situacao='corrigida', corrigida_por='admin' WHERE id=%s", (b,))
    with conn.transaction():
        conn.execute(MIGRACAO.read_text(encoding="utf-8"))                    # idempotente
    sit = dict(conn.execute("SELECT id, situacao FROM mooduo_log_erro WHERE id = ANY(%s)", ([a, b],)).fetchall())
    assert sit == {a: "ignorado", b: "corrigida"}


# ---------------------------------------------------------------- tela e CLI
def test_tela_filtra_ignorados_ignora_e_reabre(web, conn):
    msg = f"erro para ignorar {uuid.uuid4().hex[:6]}"
    applog.record_error(origem="client", mensagem=msg, caminho="/t")
    eid = _rows(conn, msg)[0][0]
    _login_admin(web)
    tela = web.get("/configuracoes/tecnico/logs").text
    assert "Ignorados" in tela and 'name="ignorar"' in tela
    r = web.post("/configuracoes/tecnico/logs/corrigir", data={"ids": [str(eid)], "ignorar": "1"})
    assert r.status_code == 200 and "ignorado" in r.text
    assert _rows(conn, msg)[0][1] == "ignorado"
    assert msg not in web.get("/configuracoes/tecnico/logs").text                     # sai dos Novos
    assert msg in web.get("/configuracoes/tecnico/logs?situacao=ignorado").text
    assert "Ignorado" in web.get(f"/configuracoes/tecnico/logs/{eid}").text
    js = web.get("/api/log/erros?since=1h").json()
    assert not any(e["id"] == eid for e in js["erros"])                             # API padrão = pendentes
    web.post("/configuracoes/tecnico/logs/corrigir", data={"ids": [str(eid)], "reabrir": "1"})
    assert _rows(conn, msg)[0][1] == "nova"


def test_cli_nao_trata_ignorado_como_pendente(conn, capsys):
    from mooduo.cli import main

    msg = f"erro ignorado no CLI {uuid.uuid4().hex[:6]}"
    eid = applog.record_error(origem="server", mensagem=msg, caminho="/cli")
    with conn.transaction():
        conn.execute("UPDATE mooduo_log_erro SET situacao='ignorado' WHERE id=%s", (eid,))
    assert main(["logs", "--since", "1h", "--json"]) == 0
    assert not any(e["id"] == eid for e in json.loads(capsys.readouterr().out)["erros"])
    assert main(["logs", "--since", "1h", "--json", "--situacao", "ignorado"]) == 0
    assert any(e["id"] == eid for e in json.loads(capsys.readouterr().out)["erros"])
    assert main(["logs", "--since", "1h", "--json", "--todas"]) == 0
    assert any(e["id"] == eid for e in json.loads(capsys.readouterr().out)["erros"])
