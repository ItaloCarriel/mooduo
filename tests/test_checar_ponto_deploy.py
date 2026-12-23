from __future__ import annotations

import importlib.util
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_CAMINHO = Path(__file__).resolve().parents[1] / "scripts" / "checar_ponto_deploy.py"
_spec = importlib.util.spec_from_file_location("checar_ponto_deploy", _CAMINHO)
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


@pytest.fixture()
def servidor():
    respostas = {rota: (303, "/login", b"") for rota in checker.ROTAS}
    respostas["/health"] = (200, None, b'{"status":"ok"}')
    chamadas = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            chamadas.append(self.path)
            status, destino, corpo = respostas.get(self.path, (404, None, b""))
            self.send_response(status)
            if destino:
                self.send_header("Location", destino)
            self.end_headers()
            self.wfile.write(corpo)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}", respostas, chamadas
        finally:
            http.shutdown()
            thread.join()


def test_health_e_rotas_registradas_sem_seguir_login(servidor):
    origem, _, chamadas = servidor
    assert checker.main([origem]) == 0
    assert chamadas == ["/health", *checker.ROTAS]


@pytest.mark.parametrize(("rota", "resposta"), [
    ("/health", (200, None, b"<html>Proxy</html>")),
    ("/health", (503, None, b'{"status":"error"}')),
    ("/ponto/registros", (404, None, b"")),
    ("/ponto/cadastros/jornadas", (200, None, b"pagina generica")),
    ("/ponto/cadastros/vinculos", (303, "//outro.example/login", b"")),
])
def test_recusa_release_incompleta_ou_resposta_inesperada(servidor, rota, resposta, capsys):
    origem, respostas, chamadas = servidor
    respostas[rota] = resposta
    assert checker.main([origem]) == 1
    assert f"FALHA {rota}:" in capsys.readouterr().out
    assert chamadas == ["/health", *checker.ROTAS]


@pytest.mark.parametrize("origem", [
    "file:///tmp", "https://usuario:senha@example.com", "https://example.com/login",
])
def test_recusa_origem_invalida(origem):
    with pytest.raises(ValueError):
        checker.checar(origem, 1)
