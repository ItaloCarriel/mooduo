"""Logs persistentes: arquivos JSON-lines, tabela mooduo_log_erro, tela e CLI."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo import applog


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def boom_routes():
    """Rotas que quebram de propósito (só nos testes)."""
    from mooduo.web.app import app

    def boom_html():
        raise RuntimeError("explodiu de propósito 42")

    def boom_api():
        raise KeyError("chave_que_falta")

    app.add_api_route("/teste/boom", boom_html, methods=["GET", "POST"])
    app.add_api_route("/api/teste/boom", boom_api, methods=["GET"])
    yield
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") not in
                            ("/teste/boom", "/api/teste/boom")]


def _rows(conn, like: str):
    return conn.execute("SELECT id, nivel, origem, ocorrencias, situacao, caminho, mensagem, traceback, request_id, "
                        "user_login, detalhe, http_status FROM mooduo_log_erro WHERE mensagem LIKE %s ORDER BY id",
                        (like,)).fetchall()


def _lines(name: str) -> list[dict]:
    p = Path(os.environ["MOODUO_LOG_DIR"]) / name
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def test_mask_esconde_senhas():
    assert applog.mask({"login": "ana", "senha": "x1", "nova_senha": "", "api_key": "k", "itens": [{"token": "t"}]}) \
        == {"login": "ana", "senha": "***", "nova_senha": "", "api_key": "***", "itens": [{"token": "***"}]}


def test_parse_since():
    now = dt.datetime.now().astimezone()
    assert abs((now - applog.parse_since("6h")) - dt.timedelta(hours=6)) < dt.timedelta(seconds=5)
    assert abs((now - applog.parse_since("30m")) - dt.timedelta(minutes=30)) < dt.timedelta(seconds=5)
    assert abs((now - applog.parse_since("2d")) - dt.timedelta(days=2)) < dt.timedelta(seconds=5)
    assert applog.parse_since("2026-11-17T08:00").tzinfo is not None
    with pytest.raises(ValueError):
        applog.parse_since("ontem")


def test_fingerprint_ignora_ids_e_numeros():
    a = applog.fingerprint("server", "HTTP 404 em /clientes/01a1e9e8-105c-7061-b0c8-3258584143bd", "/clientes/01a1e9e8-105c-7061-b0c8-3258584143bd")
    b = applog.fingerprint("server", "HTTP 404 em /clientes/01a1e9e8-105c-7063-99b6-fc792198e99a", "/clientes/01a1e9e8-105c-7063-99b6-fc792198e99a")
    assert a == b
    assert a != applog.fingerprint("client", "HTTP 404 em /clientes/1", "/clientes/x")


def test_erro_nao_tratado_mostra_codigo_grava_arquivo_e_banco(web, boom_routes, conn):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.post("/teste/boom?x=1", data={"nome": "Teste", "senha": "segredo123", "token": "abc"})
    assert r.status_code == 500
    rid = r.headers["x-request-id"]
    assert len(rid) == 8
    assert "Eita! Nosso servidor tropeçou no próprio cabo." in r.text and f"Código: {rid}" in r.text
    assert "text/html" in r.headers["content-type"]
    # errors.log: linha JSON com traceback completo e o contexto da requisição
    err = [e for e in _lines("errors.log") if e.get("request_id") == rid]
    assert err and "RuntimeError: explodiu de propósito 42" in err[0]["traceback"]
    assert err[0]["method"] == "POST" and err[0]["path"] == "/teste/boom" and err[0]["query"] == "x=1"
    assert err[0]["form"] == {"nome": "Teste", "senha": "***", "token": "***"}
    assert any(e.get("request_id") == rid for e in _lines("app.log"))
    # banco
    rows = _rows(conn, "RuntimeError: explodiu%")
    assert len(rows) == 1
    _id, nivel, origem, n, sit, caminho, msg, tb, req, login, detalhe, status = rows[0]
    assert (nivel, origem, n, sit, caminho, req, login, status) == ("error", "server", 1, "nova", "/teste/boom", rid,
                                                                    "admin", 500)
    assert "Traceback" in tb and "boom_html" in tb
    assert detalhe["form"]["senha"] == "***" and detalhe["query"] == "x=1"
    assert "segredo123" not in json.dumps(err) + json.dumps(detalhe)
    # o mesmo erro de novo soma ocorrências (mesma impressão digital, números diferentes não importam)
    web.get("/teste/boom")
    rows = _rows(conn, "RuntimeError: explodiu%")
    assert len(rows) == 1 and rows[0][3] == 2


def test_erro_na_api_devolve_json_com_codigo(web, boom_routes):
    r = web.get("/api/teste/boom")
    assert r.status_code == 500
    body = r.json()
    assert body["ok"] is False and body["request_id"] == r.headers["x-request-id"]
    assert body["detail"] == f"Algo deu errado. Código: {body['request_id']}"


def test_404_amigavel_e_registrado(web, conn):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.get("/pagina-que-nao-existe-123")
    assert r.status_code == 404 and "Página não encontrada" in r.text and r.headers["x-request-id"] in r.text
    rows = _rows(conn, "HTTP 404 em /pagina-que-nao-existe-%")
    assert rows and rows[-1][1] == "warning"
    # CNPJ/CEP não encontrado ou offline é resposta normal: não vira erro no banco
    before = conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE caminho LIKE '/api/br/%'").fetchone()[0]
    assert web.get("/api/br/cnpj/11222333000199").status_code in (422, 404, 503)
    assert conn.execute("SELECT count(*) FROM mooduo_log_erro WHERE caminho LIKE '/api/br/%'").fetchone()[0] == before


def test_erro_do_navegador(web, conn):
    r = web.post("/api/log/client", json={"kind": "error", "message": "TypeError: x is undefined",
                                          "source": "http://t/static/mooduo.js", "line": 10, "col": 3,
                                          "stack": "TypeError: x is undefined\n    at lkMap (mooduo.js:10:3)",
                                          "url": "http://testserver/clientes/novo?tipo=juridica"})
    assert r.status_code == 200 and r.json()["ok"]
    rows = _rows(conn, "[error] TypeError: x is undefined")
    assert rows and rows[0][2] == "client" and rows[0][5] == "/clientes/novo" and "lkMap" in rows[0][7]
    assert rows[0][10]["linha"] == 10
    assert any(e.get("logger") == "mooduo.client" and "x is undefined" in e["msg"] for e in _lines("errors.log"))
    assert web.post("/api/log/client", content=b"nao e json", headers={"content-type": "application/json"}
                    ).status_code == 400


def test_js_captura_erros():
    js = (Path(__file__).parent.parent / "mooduo/web/static/mooduo.js").read_text(encoding="utf-8")
    for s in ('"/api/log/client"', '"unhandledrejection"', 'addEventListener("error"', "window.fetch = function"):
        assert s in js


def test_validacao_vira_aviso(web, conn, companies):
    from mooduo.web.app import friendly_error

    class Fake(ValueError):
        pass

    assert friendly_error(Fake("O CNPJ precisa ter 14 números de teste")) == "O CNPJ precisa ter 14 números de teste"
    rows = _rows(conn, "O CNPJ precisa ter 14 números de teste%")
    assert rows and rows[0][1] == "warning" and rows[0][7] is None
    msg = friendly_error(ZeroDivisionError("divisão inesperada"))
    assert msg.startswith("Não foi possível salvar.")
    rows = _rows(conn, "erro inesperado ao salvar [ZeroDivisionError%")
    assert rows and rows[0][1] == "error"


def test_relay_registra_erros(conn):
    from mooduo.web.app import run_relay

    def quebra(*a, **k):
        raise RuntimeError("bug no relay 7")

    run_relay(quebra)
    rows = _rows(conn, "relay falhou: RuntimeError: bug no relay%")
    assert rows and rows[0][2] == "relay" and rows[0][1] == "error" and "quebra" in rows[0][7]
    run_relay(lambda *a, **k: {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0,
                               "erro": "ConnectError: nuvem fora do ar"})
    run_relay(lambda *a, **k: {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0,
                               "erro": "ConnectError: nuvem fora do ar"})
    rows = _rows(conn, "relay sem envio: ConnectError: nuvem fora do ar")
    assert len(rows) == 1 and rows[0][1] == "warning" and rows[0][3] == 2


def test_tela_logs_so_admin_filtra_e_corrige(web, conn):
    applog.record_error(origem="client", mensagem="erro para a tela 1", caminho="/x")
    eid = _rows(conn, "erro para a tela 1")[0][0]
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    r = web.get("/configuracoes/tecnico/logs", follow_redirects=False)
    assert r.status_code == 303
    assert web.get("/api/log/erros?since=1h").status_code == 403
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.get("/configuracoes/tecnico/logs")
    assert r.status_code == 200 and "erro para a tela 1" in r.text and "Logs de erro" in r.text
    assert "erro para a tela 1" in web.get("/configuracoes/tecnico/logs?origem=client&nivel=error&since=1h").text
    assert "erro para a tela 1" not in web.get("/configuracoes/tecnico/logs?origem=relay").text
    assert "erro para a tela 1" in web.get(f"/configuracoes/tecnico/logs/{eid}").text
    assert "Logs de erro" in web.get("/configuracoes").text  # menu Técnico
    js = web.get("/api/log/erros?since=1h").json()
    assert js["ok"] and any(e["id"] == eid for e in js["erros"])
    r = web.post("/configuracoes/tecnico/logs/corrigir", data={"ids": [str(eid)]})
    assert r.status_code == 200 and "corrigido" in r.text
    assert _rows(conn, "erro para a tela 1")[0][4] == "corrigida"
    assert "erro para a tela 1" not in web.get("/configuracoes/tecnico/logs").text
    assert "erro para a tela 1" in web.get("/configuracoes/tecnico/logs?situacao=corrigida").text
    # se voltar a acontecer, aparece de novo como novo
    applog.record_error(origem="client", mensagem="erro para a tela 1", caminho="/x")
    rows = _rows(conn, "erro para a tela 1")
    assert [r[4] for r in rows] == ["corrigida", "nova"]
    # reabrir o antigo não duplica o novo
    web.post("/configuracoes/tecnico/logs/corrigir", data={"ids": [str(eid)], "reabrir": "1"})
    assert [r[4] for r in _rows(conn, "erro para a tela 1")] == ["corrigida", "nova"]


def test_cli_logs_json(conn, capsys):
    from mooduo.cli import main

    applog.record_error(origem="server", mensagem="erro para o CLI", caminho="/cli", traceback="Traceback...\n")
    assert main(["logs", "--since", "1h", "--json", "--arquivos"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert any(e["mensagem"] == "erro para o CLI" and e["traceback"] for e in out["erros"])
    assert "linhas" in out
    assert main(["logs", "--since", "1h"]) == 0
    assert "erro para o CLI" in capsys.readouterr().out
    assert main(["logs", "--since", "ontem"]) == 2


def test_arquivos_rotativos(tmp_path):
    import logging

    d = applog.setup_logging("teste", tmp_path)
    try:
        lg = logging.getLogger("mooduo.teste")
        lg.info("linha info")
        try:
            1 / 0
        except ZeroDivisionError:
            lg.exception("falhou")
        hs = [h for h in logging.getLogger().handlers if getattr(h, "_mooduo_file", "").startswith("teste:")]
        assert {h.maxBytes for h in hs} == {10 * 1024 * 1024} and {h.backupCount for h in hs} == {10}
        for h in hs:
            h.flush()
        info = [json.loads(x) for x in (d / "teste.log").read_text().splitlines()]
        err = [json.loads(x) for x in (d / "teste-errors.log").read_text().splitlines()]
        assert any(e["msg"] == "linha info" for e in info) and all(e["level"] == "ERROR" for e in err)
        assert "ZeroDivisionError" in err[-1]["traceback"]
        since = dt.datetime.now().astimezone() - dt.timedelta(minutes=1)
        assert any(e["msg"] == "falhou" for e in applog.file_entries(since, d, min_level="ERROR"))
    finally:
        root = logging.getLogger()
        for h in list(root.handlers):
            if getattr(h, "_mooduo_file", "").startswith("teste:"):
                root.removeHandler(h)
                h.close()
        applog._configured.discard(f"teste:{Path(tmp_path).resolve()}")


def test_visao_nova_sem_modulo_usa_o_modulo_padrao(web, monkeypatch):
    """Herdar visão sem módulo próprio não manda mais criar módulo: abre o editor com o módulo Personalizações."""
    from mooduo.web import studio_web

    monkeypatch.setattr(studio_web, "_modules_for", lambda conn, model=None: [])
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    r = web.get("/studio/visoes/nova?model=catalogo.fabricante&vtype=form&inherit=mooduo_catalogo.fabricante_form",
                follow_redirects=False)
    assert r.status_code == 200 and "mooduo_x_personalizacoes" in r.text


# ---------------------------------------------------------------- arquivo embutido e motivo da recusa
FOTO = "data:image/jpeg;base64," + "/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAA" * 80


def test_mask_omite_arquivo_embutido_mas_mantem_texto_comum():
    out = applog.mask({"foto": FOTO, "itens": [{"assinatura": " " + FOTO}], "obs": "data: não é arquivo",
                       "url": "https://x.test/a.png"})
    assert out["foto"] == f"[arquivo omitido: {len(FOTO)} caracteres]"
    assert out["itens"][0]["assinatura"].startswith("[arquivo omitido:")
    assert out["obs"] == "data: não é arquivo" and out["url"] == "https://x.test/a.png"
    assert "/9j/" not in json.dumps(out)


def test_motivo_da_recusa():
    from mooduo.web.errors import motivo_da_recusa

    assert motivo_da_recusa(400, "módulo indisponível", b"") == "módulo indisponível"
    assert motivo_da_recusa(400, None, '{"erro": "A foto é obrigatória."}'.encode()) == "A foto é obrigatória."
    assert motivo_da_recusa(422, None, b'{"detail": [{"msg": "x"}]}') is None          # lista de validação: sem texto
    assert motivo_da_recusa(404, "Not Found", b"") is None                              # frase padrão não diz nada
    assert motivo_da_recusa(405, "Method Not Allowed", b"") is None
    assert motivo_da_recusa(400, None, b'{"erro": "corpo cortado') is None             # JSON incompleto
    assert motivo_da_recusa(400, "linha 1\n  linha 2 " + "x" * 400, b"") == ("linha 1 linha 2 " + "x" * 400)[:200]


@pytest.fixture()
def recusa_routes():
    """Rotas que recusam de propósito (só nos testes): uma por JSON, outra por HTTPException."""
    from fastapi import Body, HTTPException
    from fastapi.responses import JSONResponse

    from mooduo.web.app import app

    def recusa_json(dados: dict = Body(...)):
        return JSONResponse({"erro": "A foto precisa ter até 2 MB."}, status_code=400)

    def recusa_http(dados: dict = Body(...)):
        raise HTTPException(400, "Este módulo não está disponível nesta empresa.")

    app.add_api_route("/teste/recusa-json", recusa_json, methods=["POST"])
    app.add_api_route("/teste/recusa-http", recusa_http, methods=["POST"])
    yield
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") not in
                            ("/teste/recusa-json", "/teste/recusa-http")]


def test_recusa_4xx_registra_o_motivo_e_nao_grava_a_foto(web, recusa_routes, conn):
    r = web.post("/teste/recusa-json", json={"foto": FOTO, "latitude": -8.7, "senha": "segredo123"})
    assert r.status_code == 400
    rid = r.headers["x-request-id"]
    rows = _rows(conn, "HTTP 400 em /teste/recusa-json%")
    assert rows and rows[-1][6] == "HTTP 400 em /teste/recusa-json: A foto precisa ter até 2 MB."
    detalhe = rows[-1][10]
    assert detalhe["motivo"] == "A foto precisa ter até 2 MB."
    assert detalhe["form"]["foto"] == f"[arquivo omitido: {len(FOTO)} caracteres]" and detalhe["form"]["senha"] == "***"
    linha = [e for e in _lines("app.log") if e.get("request_id") == rid][0]
    assert linha["motivo"] == "A foto precisa ter até 2 MB." and "/9j/4AAQ" not in json.dumps(linha)

    web.post("/teste/recusa-http", json={"x": 1})
    rows = _rows(conn, "HTTP 400 em /teste/recusa-http%")
    assert rows and rows[-1][6] == "HTTP 400 em /teste/recusa-http: Este módulo não está disponível nesta empresa."
    # motivos diferentes no mesmo endereço não se misturam numa entrada só
    assert rows[-1][0] != _rows(conn, "HTTP 400 em /teste/recusa-json%")[-1][0]


def test_motivo_da_recusa_com_json_aninhado_demais_nao_levanta():
    from mooduo.web.errors import motivo_da_recusa

    assert motivo_da_recusa(400, None, b'{"erro": ' + b"[" * 4000) is None
    assert motivo_da_recusa(400, None, b"[" * 4000) is None
