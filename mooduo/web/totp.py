"""TOTP (RFC 6238) só com a biblioteca padrão: SHA-1, 6 dígitos, intervalo de 30 s (o que os aplicativos
autenticadores — Google Authenticator, Microsoft Authenticator, Authy, 1Password — esperam)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

INTERVALO = 30
DIGITOS = 6
TOLERANCIA = 1          # aceita o intervalo anterior e o seguinte (relógio do celular um pouco fora)


def novo_segredo() -> str:
    """20 bytes aleatórios em base32 (160 bits, o tamanho do SHA-1)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _chave(segredo: str) -> bytes:
    s = segredo.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def codigo(segredo: str, passo: int) -> str:
    h = hmac.new(_chave(segredo), struct.pack(">Q", passo), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITOS)
    return str(n).zfill(DIGITOS)


def passo_atual(agora: float | None = None) -> int:
    return int((time.time() if agora is None else agora) // INTERVALO)


def verificar(segredo: str, tentativa: str, ultimo_passo: int = 0, agora: float | None = None) -> int | None:
    """Passo (intervalo) que o código confirma, ou None. Só vale passo maior que ``ultimo_passo`` (sem reuso)."""
    t = "".join(ch for ch in (tentativa or "") if ch.isdigit())
    if len(t) != DIGITOS:
        return None
    atual = passo_atual(agora)
    achado = None
    for passo in range(atual - TOLERANCIA, atual + TOLERANCIA + 1):        # sem parar no primeiro: tempo constante
        if hmac.compare_digest(codigo(segredo, passo), t) and passo > ultimo_passo:
            achado = passo if achado is None else max(achado, passo)
    return achado


def uri(segredo: str, conta: str, emissor: str = "Mooduo") -> str:
    """Endereço otpauth:// que o QR code leva para o aplicativo."""
    return (f"otpauth://totp/{quote(emissor)}:{quote(conta)}?secret={segredo}&issuer={quote(emissor)}"
            f"&algorithm=SHA1&digits={DIGITOS}&period={INTERVALO}")
