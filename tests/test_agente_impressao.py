"""Programa local de impressão do PDV (agente_impressao/mooduo_impressora.py).

A impressora real não é usada nos testes: um dublê de win32print registra o que seria enviado.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import threading
import urllib.error
import urllib.request

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _carregar():
    spec = importlib.util.spec_from_file_location("mooduo_impressora", RAIZ / "agente_impressao" / "mooduo_impressora.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Dublê:
    """Imita o módulo win32print e guarda o que foi enviado."""

    PRINTER_ENUM_LOCAL = 2
    PRINTER_ENUM_CONNECTIONS = 4

    def __init__(self, nomes):
        self.nomes = nomes
        self.enviados = []

    def EnumPrinters(self, flags):
        return [(0, "", nome, "") for nome in self.nomes]

    def OpenPrinter(self, nome):
        return ("h", nome)

    def StartDocPrinter(self, h, nivel, info):
        self.enviados.append(("doc", h[1], info[2]))

    def StartPagePrinter(self, h):
        pass

    def WritePrinter(self, h, dados):
        self.enviados.append(("dados", h[1], dados))

    def EndPagePrinter(self, h):
        pass

    def EndDocPrinter(self, h):
        pass

    def ClosePrinter(self, h):
        pass


@pytest.fixture()
def agente(monkeypatch):
    mod = _carregar()
    dublê = Dublê(["Elgin i9", "Bematech LR2000 (COM3)"])
    monkeypatch.setattr(mod, "win32print", dublê)
    mod.dublê = dublê
    return mod


def test_lista_as_impressoras_instaladas(agente):
    assert agente.listar_impressoras() == ["Bematech LR2000 (COM3)", "Elgin i9"]


def test_cupom_sai_com_inicio_acentos_e_corte(agente):
    dados = agente.montar_bytes("Açúcar R$ 10,00")
    assert dados.startswith(b"\x1b@")                  # reinicia a impressora
    assert "Açúcar".encode("cp850") in dados           # acentos em CP850
    assert dados.endswith(agente.CORTE)                # corta o papel no fim


def test_imprime_em_modo_raw_na_impressora_escolhida(agente):
    agente.imprimir_raw("Elgin i9", b"teste")
    assert ("doc", "Elgin i9", "RAW") in agente.dublê.enviados
    assert ("dados", "Elgin i9", b"teste") in agente.dublê.enviados


def test_impressora_inexistente_nao_imprime(agente):
    with pytest.raises(ValueError, match="não está instalada"):
        agente.imprimir_raw("Inexistente", b"teste")
    assert agente.dublê.enviados == []


@pytest.fixture()
def servidor(agente):
    srv = agente.criar_servidor(0, ["http://pdv.local:8180"])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _pedir(url, corpo=None, origem=None, metodo=None):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(url, data=dados, method=metodo or ("POST" if dados else "GET"))
    if dados:
        req.add_header("Content-Type", "application/json")
    if origem:
        req.add_header("Origin", origem)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), json.loads(exc.read() or b"{}")


def test_pdv_autorizado_recebe_lista_e_cabecalho_cors(servidor):
    _srv, base = servidor
    status, cab, corpo = _pedir(f"{base}/impressoras", origem="http://pdv.local:8180")
    assert status == 200 and "Elgin i9" in corpo["impressoras"]
    assert cab.get("Access-Control-Allow-Origin") == "http://pdv.local:8180"


def test_origem_nao_autorizada_nao_ganha_cors(servidor):
    _srv, base = servidor
    _status, cab, _corpo = _pedir(f"{base}/impressoras", origem="http://site-estranho.com")
    assert "Access-Control-Allow-Origin" not in cab


def test_post_imprime_o_cupom_e_responde_ok(servidor, agente):
    _srv, base = servidor
    status, _cab, corpo = _pedir(f"{base}/imprimir", {"impressora": "Elgin i9", "texto": "Cupom 1"},
                                 origem="http://pdv.local:8180")
    assert status == 200 and corpo == {"ok": True}
    assert any(e[0] == "dados" and e[1] == "Elgin i9" and b"Cupom 1" in e[2] for e in agente.dublê.enviados)


def test_pedido_sem_impressora_ou_texto_e_recusado(servidor):
    _srv, base = servidor
    status, _cab, corpo = _pedir(f"{base}/imprimir", {"impressora": "", "texto": "x"})
    assert status == 400 and "informe" in corpo["erro"]


def test_programa_le_os_dados_da_maquina(servidor):
    _srv, base = servidor
    status, _cab, corpo = _pedir(f"{base}/maquina", origem="http://pdv.local:8180")
    assert status == 200 and corpo["computador"] and corpo["dispositivo"]
    assert len(corpo["mac"]) == 17 and corpo["mac"].count(":") == 5
