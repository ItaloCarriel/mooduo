"""Cookie de sessão com o atributo ``Secure`` quando o acesso é por HTTPS.

Hoje o Mooduo roda em duas situações: na rede local por ``http://`` (ex.: http://192.168.100.11:8180), onde um cookie
``Secure`` nunca chegaria de volta e ninguém conseguiria entrar, e na nuvem atrás de HTTPS (Cloudflare Tunnel),
onde o cookie precisa ser ``Secure``. Por isso a decisão é por variável de ambiente, e a instalação local não muda.

``MOODUO_COOKIE_SECURE``:

* ``auto`` (padrão): ``Secure`` só quando a requisição chegou por HTTPS (o esquema, ou ``X-Forwarded-Proto: https``
  de um proxy). Em ``http://`` local nada muda.
* ``1`` / ``sempre``: sempre ``Secure``. É o valor da nuvem: o túnel entrega ao app em ``http://`` dentro da rede
  Docker, então o esquema que o app vê não diz que o navegador usou HTTPS.
* ``0`` / ``nunca``: nunca ``Secure`` (diagnóstico).

``HttpOnly`` e ``SameSite=Lax`` já vêm do ``SessionMiddleware``; este middleware só acrescenta ``Secure`` aos cookies
``session`` (sessão) e ``mooduo_csrf`` (token CSRF lido pelo JS; ``Secure`` não impede o JS de ler em HTTPS).
"""

from __future__ import annotations

import os

COOKIES = (b"session=", b"mooduo_csrf=")
_SEMPRE = {"1", "true", "yes", "sim", "on", "sempre"}
_NUNCA = {"0", "false", "no", "nao", "não", "off", "nunca"}


def modo() -> str:
    """``auto``, ``sempre`` ou ``nunca`` (valor desconhecido cai em ``auto``, que não quebra o acesso local)."""
    v = os.getenv("MOODUO_COOKIE_SECURE", "auto").strip().lower()
    if v in _SEMPRE:
        return "sempre"
    if v in _NUNCA:
        return "nunca"
    return "auto"


def _com_secure(valor: bytes) -> bytes:
    baixo = valor.lower()
    if not valor.lower().startswith(COOKIES) or b"; secure" in baixo or baixo.endswith(b";secure"):
        return valor
    return valor + b"; Secure"


class CookieSeguroMiddleware:
    """O mais de fora (depois do ``SessionMiddleware``): marca ``Secure`` nos cookies de sessão e CSRF."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        m = modo()
        if m == "nunca":
            return await self.app(scope, receive, send)
        if m == "auto":
            proto = dict(scope.get("headers") or []).get(b"x-forwarded-proto", b"").split(b",")[0].strip().lower()
            if scope.get("scheme") != "https" and proto != b"https":
                return await self.app(scope, receive, send)

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                msg = dict(msg)
                msg["headers"] = [(k, _com_secure(v)) if k.lower() == b"set-cookie" else (k, v)
                                  for k, v in msg.get("headers") or []]
            await send(msg)

        return await self.app(scope, receive, enviar)
