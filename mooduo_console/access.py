"""Validação do JWT do Cloudflare Access (``Cf-Access-Jwt-Assertion``): assinatura RS256 pela chave do time (``kid``),
``iss``, ``aud`` e ``exp`` (``nbf`` se vier). Nunca confia em cabeçalho de e-mail sem validar. Sem dependência nova
(usa ``cryptography``, que o projeto já tem)."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


class JwtInvalido(Exception):
    """Token ausente, malformado, expirado, de outro app ou com assinatura inválida (vira 401)."""


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _int(s: str) -> int:
    return int.from_bytes(_b64(s), "big")


def chave_de_jwk(jwk: dict) -> rsa.RSAPublicKey:
    return rsa.RSAPublicNumbers(_int(jwk["e"]), _int(jwk["n"])).public_key()


class Chaves(Protocol):
    def por_kid(self, kid: str) -> rsa.RSAPublicKey | None: ...


class ChavesEstaticas:
    """Chaves em memória (testes)."""

    def __init__(self, chaves: dict[str, rsa.RSAPublicKey]):
        self._c = chaves

    def por_kid(self, kid):
        return self._c.get(kid)


class ChavesAccess:
    """Busca ``https://<time>/cdn-cgi/access/certs`` e guarda por 1 h; kid desconhecido força nova busca (no máximo 1 por minuto)."""

    def __init__(self, dominio_time: str, ttl: int = 3600):
        self.url = f"https://{dominio_time}/cdn-cgi/access/certs"
        self.ttl = ttl
        self._chaves: dict[str, rsa.RSAPublicKey] = {}
        self._em = 0.0
        self._lock = threading.Lock()

    def _buscar(self):
        import httpx

        dados = httpx.get(self.url, timeout=5).raise_for_status().json()
        self._chaves = {k["kid"]: chave_de_jwk(k) for k in dados.get("keys", []) if k.get("kty") == "RSA"}
        self._em = time.time()

    def por_kid(self, kid):
        with self._lock:
            agora = time.time()
            if kid in self._chaves and agora - self._em < self.ttl:
                return self._chaves[kid]
            if agora - self._em >= 60:
                try:
                    self._buscar()
                except Exception:
                    return None
            return self._chaves.get(kid)


@dataclass(frozen=True)
class ConfigAccess:
    dominio_time: str  # ex.: mooduo.cloudflareaccess.com
    aud: str

    @property
    def iss(self) -> str:
        return f"https://{self.dominio_time}"


def config_do_ambiente() -> ConfigAccess | None:
    d = (os.getenv("MOODUO_CONSOLE_ACCESS_TEAM") or "").strip().removeprefix("https://").strip("/")
    a = (os.getenv("MOODUO_CONSOLE_ACCESS_AUD") or "").strip()
    return ConfigAccess(d, a) if d and a else None


def validar(token: str | None, chaves: Chaves, cfg: ConfigAccess, agora: float | None = None) -> dict:
    """Devolve as claims ou levanta ``JwtInvalido``."""
    if not token:
        raise JwtInvalido("sem token")
    try:
        h64, p64, s64 = token.split(".")
        cab = json.loads(_b64(h64))
        claims = json.loads(_b64(p64))
        assinatura = _b64(s64)
    except Exception as e:
        raise JwtInvalido("token malformado") from e
    if not isinstance(cab, dict) or not isinstance(claims, dict):
        raise JwtInvalido("token malformado")
    if cab.get("alg") != "RS256":  # nunca aceitar "none" nem HS*
        raise JwtInvalido("algoritmo")
    chave = chaves.por_kid(str(cab.get("kid") or ""))
    if chave is None:
        raise JwtInvalido("kid desconhecido")
    try:
        chave.verify(assinatura, f"{h64}.{p64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as e:
        raise JwtInvalido("assinatura") from e
    t = time.time() if agora is None else agora
    exp = claims.get("exp")
    if not isinstance(exp, int | float) or t >= exp:
        raise JwtInvalido("expirado")
    nbf = claims.get("nbf")
    if isinstance(nbf, int | float) and t < nbf:
        raise JwtInvalido("ainda não vale")
    if claims.get("iss") != cfg.iss:
        raise JwtInvalido("iss")
    aud = claims.get("aud")
    if cfg.aud not in (aud if isinstance(aud, list) else [aud]):
        raise JwtInvalido("aud")
    if not isinstance(claims.get("email"), str) or not claims["email"]:
        raise JwtInvalido("sem e-mail")
    return claims
