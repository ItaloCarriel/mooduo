"""Limite de tentativas de login (por IP e por usuário) e descoberta do IP real do cliente.

Cada senha errada conta contra o usuário digitado e contra o IP. Ao chegar no limite, novas tentativas (mesmo com a
senha certa) são recusadas até o fim do bloqueio. Login que dá certo zera o contador do usuário. O estado fica na
memória do processo: reiniciar o servidor zera, o que não ajuda quem ataca de fora (e o app roda em uma réplica).

Variáveis de ambiente (todas opcionais):

* ``MOODUO_LOGIN_MAX_POR_USUARIO`` (8): falhas seguidas para o mesmo usuário na janela. ``0`` desliga essa regra.
* ``MOODUO_LOGIN_MAX_POR_IP`` (30): falhas do mesmo IP na janela. ``0`` desliga essa regra.
* ``MOODUO_LOGIN_JANELA_SEGUNDOS`` (900): janela em que as falhas contam.
* ``MOODUO_LOGIN_BLOQUEIO_SEGUNDOS`` (900): quanto dura o bloqueio.
* ``MOODUO_PROXIES_CONFIAVEIS`` (vazio): IPs/CIDRs (separados por vírgula) de proxies de confiança, como o
  ``cloudflared`` na rede do Compose. Só quando a conexão vem de um deles o cabeçalho ``CF-Connecting-IP`` vale; senão
  vale o IP do socket (um cabeçalho que qualquer um escreve não pode escolher o IP que o limite enxerga).
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time

log = logging.getLogger("mooduo.login")

_MAX_CHAVES = 20000


def _inteiro(nome: str, padrao: int) -> int:
    try:
        return max(0, int(os.getenv(nome, "").strip() or padrao))
    except ValueError:
        return padrao


def max_usuario() -> int:
    return _inteiro("MOODUO_LOGIN_MAX_POR_USUARIO", 8)


def max_ip() -> int:
    return _inteiro("MOODUO_LOGIN_MAX_POR_IP", 30)


def janela() -> int:
    return _inteiro("MOODUO_LOGIN_JANELA_SEGUNDOS", 900) or 900


def bloqueio() -> int:
    return _inteiro("MOODUO_LOGIN_BLOQUEIO_SEGUNDOS", 900) or 900


# ------------------------------------------------------------------ IP do cliente
def _redes_confiaveis():
    redes = []
    for pedaco in os.getenv("MOODUO_PROXIES_CONFIAVEIS", "").split(","):
        pedaco = pedaco.strip()
        if not pedaco:
            continue
        try:
            redes.append(ipaddress.ip_network(pedaco, strict=False))
        except ValueError:
            log.warning("MOODUO_PROXIES_CONFIAVEIS: ignorei %r (não é IP nem CIDR)", pedaco)
    return redes


def _ip_valido(texto: str) -> str | None:
    try:
        return str(ipaddress.ip_address(texto.strip()))
    except ValueError:
        return None


def ip_do_cliente(request) -> str:
    """IP de quem está acessando. ``CF-Connecting-IP`` só vale se o socket é de um proxy confiável configurado."""
    socket_ip = (request.client.host if request.client else "") or "desconhecido"
    redes = _redes_confiaveis()
    if redes:
        peer = _ip_valido(socket_ip)
        if peer and any(ipaddress.ip_address(peer) in r for r in redes):
            real = _ip_valido(request.headers.get("cf-connecting-ip", ""))
            if real:
                return real
    return socket_ip


# ------------------------------------------------------------------ contadores
class _Entrada:
    __slots__ = ("falhas", "bloqueado_ate")

    def __init__(self):
        self.falhas: list[float] = []
        self.bloqueado_ate = 0.0


_lock = threading.Lock()
_estado: dict[str, _Entrada] = {}


def zerar() -> None:
    """Para os testes."""
    with _lock:
        _estado.clear()


def _chave_usuario(login: str) -> str:
    return "u:" + (login or "").strip().lower()[:200]


def _chave_ip(ip: str) -> str:
    return "i:" + ip[:64]


def _limpar(agora: float) -> None:
    if len(_estado) < _MAX_CHAVES:
        return
    j = janela()
    for k in [k for k, e in _estado.items() if e.bloqueado_ate <= agora and not [t for t in e.falhas if agora - t < j]]:
        del _estado[k]


def segundos_bloqueado(ip: str, login: str, agora: float | None = None) -> int:
    """0 se pode tentar; senão quantos segundos faltam."""
    agora = time.time() if agora is None else agora
    with _lock:
        resto = 0.0
        for k in (_chave_ip(ip), _chave_usuario(login)):
            e = _estado.get(k)
            if e and e.bloqueado_ate > agora:
                resto = max(resto, e.bloqueado_ate - agora)
    return int(resto) + 1 if resto > 0 else 0


def registrar_falha(ip: str, login: str, agora: float | None = None) -> None:
    agora = time.time() if agora is None else agora
    j = janela()
    with _lock:
        _limpar(agora)
        for k, maximo in ((_chave_ip(ip), max_ip()), (_chave_usuario(login), max_usuario())):
            if not maximo:
                continue
            e = _estado.setdefault(k, _Entrada())
            e.falhas = [t for t in e.falhas if agora - t < j]
            e.falhas.append(agora)
            if len(e.falhas) >= maximo:
                e.bloqueado_ate = agora + bloqueio()
                e.falhas = []
                log.warning("login bloqueado por %ss: %s (limite de %s falhas em %ss)", bloqueio(),
                            "IP " + ip if k.startswith("i:") else "usuário " + (login or "")[:60], maximo, j)


def registrar_sucesso(login: str) -> None:
    with _lock:
        _estado.pop(_chave_usuario(login), None)


def mensagem(segundos: int) -> str:
    minutos = max(1, -(-segundos // 60))
    return (f"Muitas tentativas de entrada. Por segurança, aguarde {minutos} "
            f"{'minuto' if minutos == 1 else 'minutos'} e tente de novo.")
