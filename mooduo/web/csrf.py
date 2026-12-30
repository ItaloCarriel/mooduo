"""Proteção CSRF: token por sessão, conferido em todo POST/PUT/PATCH/DELETE de quem está logado.

Como funciona (docs/PADROES.md › Segurança):

* O token nasce na sessão assinada (``session["csrf"]``) e muda no login e no logout.
* O navegador o recebe de dois jeitos: ``<meta name="csrf-token">`` no layout e o cookie ``mooduo_csrf`` (legível
  pelo JS, SameSite=Lax). O cookie mantém o PDV offline funcionando com a página guardada em cache.
* ``/static/csrf.js`` manda o cabeçalho ``X-CSRF-Token`` em todo fetch/XHR que altera dado e põe o campo oculto
  ``csrf_token`` em todo ``<form method="post">`` na hora do envio (inclusive ``form.submit()``). A macro
  ``{{ csrf_campo() }}`` faz o mesmo no HTML gerado no servidor.
* Este middleware confere o token e **tira o campo ``csrf_token`` do corpo** antes de chegar às rotas, que
  continuam recebendo exatamente os campos de antes.
* Origem: POST com ``Origin``/``Referer`` de outro site é recusado (403) mesmo nas rotas isentas de token.
* Isentos de token: webhooks com segredo próprio, API com ``Authorization: Bearer``, links públicos assinados
  (aprovação, mesa, assinatura do pet shop, site público), log do navegador, login/logout e os envios em lote do
  PDV offline e do terminal do restaurante (que continuam com a checagem de origem).
* Sem login não há o que proteger com token (a rota manda para o login); a checagem de origem vale igual.

``MOODUO_CSRF``: ``bloquear`` (padrão), ``registrar`` (só avisa no log, para diagnóstico) ou ``desligado``.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
from urllib.parse import urlsplit

from markupsafe import Markup, escape

log = logging.getLogger("mooduo.csrf")

CAMPO = "csrf_token"
CABECALHO = b"x-csrf-token"
COOKIE = "mooduo_csrf"
METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
# Não criam sessão nem precisam de token: arquivos, saúde e páginas públicas.
SEM_SESSAO = ("/static/", "/design/", "/health", "/favicon", "/apple-touch", "/s/", "/m/", "/aprovar/",
              "/petshop/assinar/", "/locacao/assinar-cliente/", "/t/", "/api/v1/", "/api/restaurante/pix/aviso/", "/email/sair/")
# Dispensam o token (têm outra garantia), mas passam pela checagem de origem.
ISENTOS_TOKEN = ("/api/v1/servicos/", "/email/sair/", "/aprovar/", "/m/", "/petshop/assinar/", "/locacao/assinar-cliente/", "/t/", "/s/", "/api/log/client",
                 "/login", "/logout", "/pdv/api/sincronizar", "/restaurante/terminal/lote")
# Dispensam também a checagem de origem: chamadas de servidor para servidor e o site público em domínio próprio.
ISENTOS_TOTAL = ("/api/infinitepay/aviso/", "/api/ecommerce/infinitepay/", "/api/ecommerce/mercado-pago/", "/api/restaurante/pix/aviso/", "/s/", "/email/sair/")
LIMITE_LEITURA = 8 * 1024 * 1024        # até onde o corpo multipart é lido à procura do campo


def modo() -> str:
    m = os.getenv("MOODUO_CSRF", "bloquear").strip().lower()
    return m if m in ("bloquear", "registrar", "desligado") else "bloquear"


def _casa(path: str, prefixos: tuple[str, ...]) -> bool:
    return any(path == p.rstrip("/") or path.startswith(p) for p in prefixos)


def novo_token() -> str:
    return secrets.token_urlsafe(32)


def token_da_sessao(session) -> str:
    """Token atual (cria se faltar). Para templates e testes."""
    if session is None:
        return ""
    t = session.get("csrf")
    if not t:
        t = session["csrf"] = novo_token()
    return t


# ------------------------------------------------------------------ Jinja
def instalar_jinja(env) -> None:
    """``{{ csrf_token() }}`` no meta do layout e ``{{ csrf_campo() }}`` dentro de formulários POST."""
    from jinja2 import pass_context

    @pass_context
    def csrf_token(ctx) -> str:
        req = ctx.get("request")
        sess = req.scope.get("session") if req is not None else None
        return token_da_sessao(sess) if sess is not None else ""

    @pass_context
    def csrf_campo(ctx) -> Markup:
        t = csrf_token(ctx)
        return Markup(f'<input type="hidden" name="{CAMPO}" value="{escape(t)}">') if t else Markup("")

    env.globals.update(csrf_token=csrf_token, csrf_campo=csrf_campo)


# ------------------------------------------------------------------ corpo
def _tira_campo_urlencoded(corpo: bytes) -> tuple[str | None, bytes]:
    achado, partes = None, []
    for seg in corpo.split(b"&"):
        if seg.startswith(CAMPO.encode() + b"="):
            if achado is None:
                from urllib.parse import unquote_plus

                achado = unquote_plus(seg[len(CAMPO) + 1:].decode("latin-1"))
            continue
        partes.append(seg)
    return achado, b"&".join(partes)


def _fronteira(ctype: str) -> bytes | None:
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    return m.group(1).encode("latin-1") if m else None


def _tira_campo_multipart(buf: bytes, fronteira: bytes) -> tuple[str | None, bytes, bool]:
    """Procura a parte ``csrf_token`` já inteira no trecho lido. Devolve (token, trecho sem a parte, achou)."""
    delim = b"--" + fronteira
    padrao = re.compile(
        re.escape(delim) + rb'\r\nContent-Disposition: form-data; name="' + CAMPO.encode()
        + rb'"\r\n(?:[^\r\n]+\r\n)*\r\n([^\r\n]*)\r\n(?=' + re.escape(delim) + rb')', re.I)
    m = padrao.search(buf)
    if not m:
        return None, buf, False
    return m.group(1).decode("latin-1"), buf[:m.start()] + buf[m.end():], True


def _mesmo_host(valor: str, hosts: set[str]) -> bool:
    try:
        return urlsplit(valor).netloc.lower() in hosts
    except ValueError:
        return False


class CSRFMiddleware:
    """Middleware ASGI. Precisa ficar **dentro** do SessionMiddleware (lê e grava ``scope["session"]``)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or modo() == "desligado":
            return await self.app(scope, receive, send)
        path = scope.get("path") or "/"
        metodo = scope.get("method", "GET").upper()
        session = scope.get("session")
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        cria_sessao = session is not None and not _casa(path, SEM_SESSAO)
        uid_antes = session.get("uid") if session is not None else None
        if cria_sessao and not session.get("csrf"):
            session["csrf"] = novo_token()

        if metodo not in METODOS_SEGUROS and not _casa(path, ISENTOS_TOTAL):
            motivo = self._origem_estranha(headers)
            if motivo:
                return await self._recusa(scope, receive, send, motivo, sempre=True)
            # o campo csrf_token sai do corpo sempre (as rotas nunca o veem), mesmo quando o cabeçalho já veio
            # This specific bounded upload route validates the header again itself.
            # Do not pre-buffer multipart here: the route enforces a 4 MiB cap.
            if metodo == "POST" and re.fullmatch(r"/chat/evolution/[0-9a-fA-F-]{36}/anexos", path):
                do_corpo = None
            else:
                do_corpo, receive, scope = await self._token_do_corpo(scope, receive, headers)
            precisa = (uid_antes is not None and not _casa(path, ISENTOS_TOKEN)
                       and not headers.get(b"authorization", b"").lower().startswith(b"bearer "))
            if precisa:
                esperado = (session or {}).get("csrf") or ""
                enviado = headers.get(CABECALHO, b"").decode("latin-1").strip() or do_corpo or ""
                ok = bool(esperado and enviado) and hmac.compare_digest(enviado.encode(), esperado.encode())
                if not ok:
                    r = await self._recusa(scope, receive, send,
                                           "token ausente" if not enviado else "token inválido")
                    if r is not False:
                        return r

        cookie_atual = self._cookie(headers)
        https = scope.get("scheme") == "https" or headers.get(b"x-forwarded-proto", b"") == b"https"

        async def send_wrapper(message):
            if message["type"] == "http.response.start" and session is not None:
                if cria_sessao or session.get("csrf"):
                    if session.get("uid") != uid_antes or not session.get("csrf"):
                        session["csrf"] = novo_token()          # login, logout ou troca de usuário: token novo
                    t = session["csrf"]
                    if t != cookie_atual:
                        attrs = f"{COOKIE}={t}; Path=/; SameSite=Lax" + ("; Secure" if https else "")
                        message.setdefault("headers", [])
                        message["headers"] = list(message["headers"]) + [(b"set-cookie", attrs.encode("latin-1"))]
            await send(message)

        return await self.app(scope, receive, send_wrapper)

    # -------------------------------------------------------------- auxiliares
    @staticmethod
    def _cookie(headers) -> str:
        bruto = headers.get(b"cookie", b"").decode("latin-1")
        for pedaco in bruto.split(";"):
            k, _, v = pedaco.strip().partition("=")
            if k == COOKIE:
                return v
        return ""

    @staticmethod
    def _origem_estranha(headers) -> str:
        hosts = {h.decode("latin-1").lower() for h in (headers.get(b"host"), headers.get(b"x-forwarded-host")) if h}
        if not hosts:
            return ""
        origem = headers.get(b"origin", b"").decode("latin-1").strip()
        if origem and origem != "null":
            return "" if _mesmo_host(origem, hosts) else f"origem {urlsplit(origem).netloc or origem}"
        referer = headers.get(b"referer", b"").decode("latin-1").strip()
        if referer and not _mesmo_host(referer, hosts):
            return f"referer de {urlsplit(referer).netloc}"
        return ""

    async def _token_do_corpo(self, scope, receive, headers):
        """Lê o campo ``csrf_token`` do formulário, tira ele do corpo e devolve um ``receive`` que repete o resto."""
        ctype = headers.get(b"content-type", b"").decode("latin-1")
        baixo = ctype.lower()
        if "application/x-www-form-urlencoded" in baixo:
            corpo, mais = b"", True
            while mais:
                msg = await receive()
                if msg["type"] != "http.request":
                    return None, self._repete([msg], receive), scope
                corpo += msg.get("body", b"")
                mais = msg.get("more_body", False)
            token, novo = _tira_campo_urlencoded(corpo)
            return token, self._repete([{"type": "http.request", "body": novo, "more_body": False}], receive), \
                self._ajusta_tamanho(scope, len(corpo) - len(novo))
        fronteira = _fronteira(ctype) if "multipart/form-data" in baixo else None
        if not fronteira:
            return None, receive, scope
        buf, mais = b"", True
        while mais and len(buf) < LIMITE_LEITURA:
            msg = await receive()
            if msg["type"] != "http.request":
                return None, self._repete([{"type": "http.request", "body": buf, "more_body": True}, msg], receive), \
                    scope
            buf += msg.get("body", b"")
            mais = msg.get("more_body", False)
            token, novo, achou = _tira_campo_multipart(buf, fronteira)
            if achou:
                return token, self._repete([{"type": "http.request", "body": novo, "more_body": mais}], receive), \
                    self._ajusta_tamanho(scope, len(buf) - len(novo))
        return None, self._repete([{"type": "http.request", "body": buf, "more_body": mais}], receive), scope

    @staticmethod
    def _repete(mensagens, receive):
        fila = list(mensagens)

        async def receive2():
            if fila:
                return fila.pop(0)
            return await receive()

        return receive2

    @staticmethod
    def _ajusta_tamanho(scope, tirados: int):
        if not tirados:
            return scope
        novos = []
        for k, v in scope.get("headers") or []:
            if k.lower() == b"content-length":
                try:
                    v = str(max(0, int(v) - tirados)).encode()
                except ValueError:
                    pass
            novos.append((k, v))
        return {**scope, "headers": novos}

    async def _recusa(self, scope, receive, send, motivo: str, sempre: bool = False):
        path = scope.get("path")
        if modo() == "registrar" and not sempre:
            log.warning("CSRF (só registro): %s em %s %s", motivo, scope.get("method"), path)
            return False
        log.warning("CSRF recusado: %s em %s %s", motivo, scope.get("method"), path)
        texto = "A página ficou desatualizada ou o envio não veio do Mooduo. Recarregue a página e tente de novo."
        from .errors import error_page, new_request_id, wants_json

        accept = dict(scope.get("headers") or []).get(b"accept", b"")
        if wants_json(scope) or b"application/json" in accept or path.startswith("/pdv/api/"):
            corpo = json.dumps({"ok": False, "detail": texto, "erro": texto}).encode()
            tipo = b"application/json"
        else:
            corpo = error_page(new_request_id(), 403, texto).encode()
            tipo = b"text/html; charset=utf-8"
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", tipo), (b"content-length", str(len(corpo)).encode())]})
        await send({"type": "http.response.body", "body": corpo})
        return None
