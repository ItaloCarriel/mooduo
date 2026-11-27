"""Programa local de impressão do PDV Mooduo (Windows).

Roda no PC do caixa e fica escutando só em 127.0.0.1. O PDV pede a lista das impressoras
instaladas e manda o cupom; o programa envia os bytes direto à impressora pelo spooler do
Windows (modo RAW), sem diálogo. Serve para impressoras USB e COM, desde que estejam
instaladas no Windows com o driver.

Uso:  python mooduo_impressora.py --origem http://192.168.100.11:8180
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:  # pywin32; ausente em ambientes sem Windows (os testes trocam por um dublê)
    import win32print
except ImportError:  # pragma: no cover
    win32print = None

ESC_INICIO = b"\x1b@"            # ESC @: reinicia a impressora
CORTE = b"\x1dV\x42\x00"         # GS V 66 0: avança e corta o papel
MAX_TEXTO = 200_000              # bytes do pedido; um cupom real cabe com folga


def listar_impressoras() -> list[str]:
    if win32print is None:
        raise RuntimeError("pywin32 não está instalado neste PC.")
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    return sorted({p[2] for p in win32print.EnumPrinters(flags)})


def _guid_da_maquina() -> str | None:
    """Identificador fixo do Windows (MachineGuid). Não muda ao trocar de rede."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as chave:
            return str(winreg.QueryValueEx(chave, "MachineGuid")[0])
    except Exception:  # noqa: BLE001 — fora do Windows ou sem permissão
        return None


def dados_da_maquina() -> dict:
    """Nome do computador, MAC da placa de rede, IPs locais e identificador do dispositivo (para o cadastro do caixa)."""
    import socket
    import uuid as _uuid

    nome = socket.gethostname()
    no = _uuid.getnode()
    mac = ":".join(f"{(no >> s) & 0xFF:02X}" for s in range(40, -1, -8))
    ips: list[str] = []
    try:                                     # IP da rota principal; UDP sem enviar nada
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(nome, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return {"computador": nome, "mac": mac, "ips": ips, "dispositivo": _guid_da_maquina() or f"MAC-{mac.replace(':', '')}"}


def montar_bytes(texto: str) -> bytes:
    """Texto do cupom em CP850 (acentos de impressora térmica), com avanço e corte no final."""
    corpo = texto.replace("\r\n", "\n").encode("cp850", errors="replace")
    return ESC_INICIO + corpo + b"\n\n\n\n" + CORTE


def imprimir_raw(nome: str, dados: bytes) -> None:
    if win32print is None:
        raise RuntimeError("pywin32 não está instalado neste PC.")
    if nome not in listar_impressoras():
        raise ValueError(f"A impressora '{nome}' não está instalada neste PC. Confira o nome no Windows.")
    handle = win32print.OpenPrinter(nome)
    try:
        win32print.StartDocPrinter(handle, 1, ("Cupom Mooduo", None, "RAW"))
        try:
            win32print.StartPagePrinter(handle)
            win32print.WritePrinter(handle, dados)
            win32print.EndPagePrinter(handle)
        finally:
            win32print.EndDocPrinter(handle)
    finally:
        win32print.ClosePrinter(handle)


class Pedidos(BaseHTTPRequestHandler):
    server_version = "MooduoImpressora/1.0"

    def _cors(self) -> None:
        origem = self.headers.get("Origin", "")
        permitidas = self.server.origens
        if "*" in permitidas or origem in permitidas:
            self.send_header("Access-Control-Allow-Origin", origem or "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")

    def _json(self, status: int, corpo: dict) -> None:
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_OPTIONS(self) -> None:  # noqa: N802 - nome exigido pelo http.server
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        caminho = self.path.split("?")[0]
        if caminho == "/":
            self._json(200, {"programa": "Mooduo impressão", "ok": True})
        elif caminho == "/maquina":
            self._json(200, dados_da_maquina())
        elif caminho == "/impressoras":
            try:
                self._json(200, {"impressoras": listar_impressoras()})
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"erro": str(exc)})
        else:
            self._json(404, {"erro": "não encontrado"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/imprimir":
            self._json(404, {"erro": "não encontrado"})
            return
        tamanho = int(self.headers.get("Content-Length") or 0)
        if tamanho > MAX_TEXTO:
            self._json(413, {"erro": "cupom grande demais"})
            return
        try:
            pedido = json.loads(self.rfile.read(tamanho) or b"{}")
        except ValueError:
            self._json(400, {"erro": "pedido inválido"})
            return
        nome = str(pedido.get("impressora") or "").strip()
        texto = str(pedido.get("texto") or "")
        if not nome or not texto:
            self._json(400, {"erro": "informe a impressora e o texto do cupom"})
            return
        try:
            imprimir_raw(nome, montar_bytes(texto))
            self._json(200, {"ok": True})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"erro": str(exc)})

    def log_message(self, formato, *args) -> None:  # sem registro de cada pedido no terminal
        return


def criar_servidor(porta: int, origens: list[str]) -> ThreadingHTTPServer:
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Pedidos)
    servidor.origens = set(origens)
    return servidor


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Programa de impressão do PDV Mooduo.")
    parser.add_argument("--porta", type=int, default=9911, help="porta local (padrão 9911)")
    parser.add_argument("--origem", action="append", default=[],
                        help="endereço do PDV que pode usar o programa, ex.: http://192.168.100.11:8180 (pode repetir)")
    args = parser.parse_args(argv)
    origens = args.origem or ["*"]
    servidor = criar_servidor(args.porta, origens)
    print(f"Mooduo impressão escutando em http://127.0.0.1:{args.porta} para {', '.join(origens)}")
    servidor.serve_forever()


if __name__ == "__main__":
    main()
