"""Identidade do terminal do caixa: nome da máquina, IP local, MAC e identificadores.

A captura roda no servidor do Mooduo, que fica na máquina do caixa (ou na rede dela).
O IP vem do navegador quando ele está em outra máquina da rede; sem isso, da interface de saída.
O MAC é o da primeira placa física que o sistema reporta. Nada disso sai da máquina.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import uuid

_MAC_RE = re.compile(r"^[0-9A-F]{2}([:-]?[0-9A-F]{2}){5}$")


def formatar_mac(numero: int) -> str:
    h = f"{numero:012X}"
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


def normalizar_mac(texto: str | None) -> str | None:
    """Aceita 00:1A:2B:3C:4D:5E, 00-1A-2B-3C-4D-5E ou 001A2B3C4D5E. Vazio vira None."""
    s = (texto or "").strip().upper()
    if not s:
        return None
    if not _MAC_RE.match(s):
        raise ValueError("MAC inválido. Use seis pares de letras e números, como 00:1A:2B:3C:4D:5E.")
    digitos = re.sub(r"[^0-9A-F]", "", s)
    return formatar_mac(int(digitos, 16))


def normalizar_ip(texto: str | None) -> str | None:
    s = (texto or "").strip()
    if not s:
        return None
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        raise ValueError("IP inválido. Use um endereço como 192.168.0.20.") from None


def mac_da_placa() -> str | None:
    """MAC da placa de rede. uuid.getnode() sorteia um número com o bit de multicast quando não acha a placa."""
    numero = uuid.getnode()
    if (numero >> 40) & 0x01:
        return None
    return formatar_mac(numero)


def ip_local(ip_do_navegador: str | None = None) -> str:
    candidatos = []
    if ip_do_navegador:
        candidatos.append(ip_do_navegador)
    try:  # não envia pacote: só pergunta ao sistema qual interface sairia para a rede
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            candidatos.append(s.getsockname()[0])
    except OSError:
        pass
    for c in candidatos:
        try:
            ip = ipaddress.ip_address(c)
        except ValueError:
            continue
        if not ip.is_loopback and not ip.is_unspecified and not ip.is_link_local:
            return str(ip)
    return "127.0.0.1"


def identificador_do_dispositivo() -> str:
    """GUID da máquina (Windows) ou machine-id (Linux). Sem nenhum dos dois, um id derivado do nome e da placa."""
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
            guid, _tipo = winreg.QueryValueEx(k, "MachineGuid")
            if guid:
                return str(guid).lower()
    except (ImportError, OSError):
        pass
    for caminho in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(caminho, encoding="ascii") as f:
                valor = f.read().strip()
            if valor:
                return valor
        except OSError:
            continue
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{socket.gethostname()}|{mac_da_placa() or ''}"))


def capturar(ip_do_navegador: str | None = None) -> dict:
    """Dados da máquina em uso, para gravar no caixa. O identificador do terminal é novo a cada caixa."""
    return {
        "nome_computador": socket.gethostname() or None,
        "ip_local": ip_local(ip_do_navegador),
        "mac": mac_da_placa(),
        "identificador_dispositivo": identificador_do_dispositivo(),
        "identificador_terminal": str(uuid.uuid4()),
    }
