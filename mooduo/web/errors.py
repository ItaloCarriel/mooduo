"""Middleware de erros: id da requisição, log de 4xx/5xx e página amigável.

Fica dentro do SessionMiddleware (lê ``scope["session"]`` para saber o usuário e
a empresa). Não depende do app: o stub de nuvem usa o mesmo, sem banco.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
import traceback
import urllib.parse
from http import HTTPStatus

from starlette.concurrency import run_in_threadpool

from ..applog import mask, record_error, request_ctx
from .paginas_erro import error_page  # noqa: F401 — as telas importam daqui

log = logging.getLogger("mooduo.http")
MAX_BODY = 256 * 1024
# 4xx que fazem parte do fluxo normal (consulta CNPJ/CEP que não achou, login, etc.): só vão para o app.log
QUIET_PREFIXES = ("/static/", "/design/", "/favicon", "/api/br/", "/api/log/", "/health", "/apple-touch")
QUIET_STATUS = {401}
MAX_CORPO_MOTIVO = 4096         # só o começo da resposta JSON: a recusa ({"erro": "..."}) é curta
MAX_MOTIVO = 200


def new_request_id() -> str:
    return secrets.token_hex(4).upper()


def motivo_da_recusa(code: int, detail: str | None, corpo: bytes) -> str | None:
    """Por que o 4xx foi recusado, para o log não dizer só "HTTP 400 em /x".

    Vem do ``HTTPException.detail`` (o handler do app guarda no contexto) ou do texto de ``erro``/``detail``/
    ``mensagem`` da resposta JSON. A frase padrão do código ("Not Found", "Method Not Allowed") não diz nada e fica
    de fora, para 404/405 de endereço digitado continuarem somando numa entrada só."""
    texto = detail
    if not texto and corpo:
        try:
            dados = json.loads(corpo)
        except (ValueError, RecursionError):      # JSON cortado ou aninhado demais: sem motivo, o log segue
            dados = None
        if isinstance(dados, dict):
            texto = next((v for k in ("erro", "detail", "mensagem", "message", "error")
                          if isinstance(v := dados.get(k), str) and v.strip()), None)
    texto = " ".join(str(texto or "").split())[:MAX_MOTIVO]
    try:
        padrao = HTTPStatus(code).phrase
    except ValueError:
        padrao = ""
    return None if not texto or texto.lower() == padrao.lower() else texto


def wants_json(scope) -> bool:
    path = scope.get("path", "")
    if path.startswith("/api/") or path.startswith("/sync/"):
        return True
    for k, v in scope.get("headers") or []:
        if k == b"accept":
            return b"application/json" in v and b"text/html" not in v
    return False


def _parse_form(body: bytes, ctype: str):
    if not body:
        return None
    try:
        if "application/x-www-form-urlencoded" in ctype:
            pairs = urllib.parse.parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)
            out: dict = {}
            for k, v in pairs:
                out[k] = v if k not in out else (out[k] if isinstance(out[k], list) else [out[k]]) + [v]
            return mask(out)
        if "application/json" in ctype:
            return mask(json.loads(body))
    except (ValueError, UnicodeDecodeError):
        return {"_corpo": body[:500].decode("utf-8", "replace")}
    return None


class ErrorMiddleware:
    def __init__(self, app, *, service: str = "app", record_db: bool = True, capture_body: bool = True):
        self.app = app
        self.capture_body = capture_body
        self.service = service
        self.record_db = record_db

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = new_request_id()
        sess = scope.get("session") or {}
        path = scope.get("path") or ""
        google_retorno = path.rstrip("/").endswith("/loja-online/conta/google/retorno")
        loja_post = path.rstrip("/").endswith("/loja-online/acao")
        if google_retorno:
            scope.setdefault("state", {})["loja_google_query"] = scope.get("query_string", b"")
            # Uvicorn e o log do ERP veem a URL sem code/state.
            scope["query_string"] = b""
        qs = scope.get("query_string", b"").decode("latin-1")
        ctx = {"request_id": rid, "method": scope.get("method"), "path": scope.get("path"),
               "query": qs or None, "user": None, "user_id": sess.get("uid"), "company": sess.get("company_id"),
               "form": None, "recorded": False}
        token = request_ctx.set(ctx)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        ctx["referer"] = None if google_retorno or loja_post else headers.get("referer")
        ctx["host"] = headers.get("host")
        ctype = headers.get("content-type", "")

        # Guarda o corpo dos formulários (pequenos) para o log e devolve-o intacto ao app.
        body_msgs: list = []
        if self.capture_body and not loja_post and scope.get("method") in ("POST", "PUT", "PATCH", "DELETE") and (
                "x-www-form-urlencoded" in ctype or "application/json" in ctype):
            size, more = 0, True
            while more:
                msg = await receive()
                body_msgs.append(msg)
                if msg["type"] != "http.request":
                    break
                size += len(msg.get("body", b""))
                more = msg.get("more_body", False)
                if size > MAX_BODY:
                    break
            if size <= MAX_BODY:
                ctx["form"] = _parse_form(b"".join(m.get("body", b"") for m in body_msgs), ctype)
        elif "multipart/form-data" in ctype:
            ctx["form"] = {"_multipart": True}

        async def replay():
            if body_msgs:
                return body_msgs.pop(0)
            return await receive()

        status = {"code": None, "started": False, "json": False, "corpo": b""}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                status["started"] = True
                message.setdefault("headers", [])
                # Recusa em JSON ({"erro": ...}, {"detail": ...}): guarda o começo do corpo para o log dizer o motivo.
                status["json"] = status["code"] >= 400 and any(
                    k.lower() == b"content-type" and b"application/json" in v for k, v in message["headers"])
                message["headers"] = list(message["headers"]) + [(b"x-request-id", rid.encode())]
                if status["code"] == 403:
                    # A recusa depende da sessão/permissões atuais. Não reutilizá-la
                    # depois de trocar usuário, empresa ou grupo de acesso.
                    message["headers"] = [
                        (k, v) for k, v in message["headers"] if k.lower() != b"cache-control"
                    ] + [(b"cache-control", b"private, no-store")]
            elif message["type"] == "http.response.body" and status["json"] and len(status["corpo"]) < MAX_CORPO_MOTIVO:
                status["corpo"] += message.get("body", b"")
            await send(message)

        t0 = time.monotonic()
        try:
            await self.app(scope, replay if body_msgs else receive, send_wrapper)
        except Exception as exc:  # noqa: BLE001
            tb = traceback.format_exc()
            ctx["_logged_500"] = True
            log.error("erro não tratado: %s: %s", type(exc).__name__, exc, exc_info=True,
                      extra={"status": 500, "query": ctx["query"], "form": ctx["form"], "event": "unhandled"})
            if self.record_db and not ctx["recorded"]:
                await run_in_threadpool(self._record, ctx, "error", f"{type(exc).__name__}: {exc}", tb, 500,
                                        type(exc).__name__)
            if status["started"]:
                raise
            await self._send_page(send, rid, 500, scope)
            status["code"] = 500
        finally:
            code = status["code"] or 0
            ms = round((time.monotonic() - t0) * 1000)
            path = scope.get("path", "")
            extra = {"status": code, "ms": ms, "query": ctx["query"], "event": "http"}
            quiet = code in QUIET_STATUS or path.startswith(QUIET_PREFIXES)
            if code >= 500 and quiet and code != 500:
                # ex.: /api/br/cep → 503 "sem internet": resposta esperada, não é bug
                log.warning("%s %s → %s", scope.get("method"), path, code, extra=extra)
            elif code >= 500:
                if not ctx.get("_logged_500"):
                    log.error("%s %s → %s", scope.get("method"), path, code, extra={**extra, "form": ctx["form"]})
                if self.record_db and not ctx["recorded"]:
                    await run_in_threadpool(self._record, ctx, "error", f"HTTP {code} em {path}", None, code, None)
            elif code >= 400:
                motivo = motivo_da_recusa(code, ctx.get("motivo"), status["corpo"])
                ctx["motivo"] = motivo
                log.log(logging.INFO if quiet else logging.WARNING, "%s %s → %s", scope.get("method"), path, code,
                        extra={**extra, "form": None if quiet else ctx["form"], **({"motivo": motivo} if motivo else {})})
                if self.record_db and not quiet and not ctx["recorded"]:
                    texto = f"HTTP {code} em {path}" + (f": {motivo}" if motivo else "")
                    await run_in_threadpool(self._record, ctx, "warning", texto, None, code, None,
                                            situacao_4xx(code, ctx))
            else:
                log.info("%s %s → %s", scope.get("method"), path, code, extra=extra)
            request_ctx.reset(token)

    def _record(self, ctx, nivel, msg, tb, code, exc_type, situacao="nova"):
        ctx["recorded"] = True
        record_error(origem="server", nivel=nivel, mensagem=msg, traceback=tb, caminho=ctx["path"],
                     metodo=ctx["method"], http_status=code, request_id=ctx["request_id"],
                     user_id=ctx.get("user_id"), user_login=ctx.get("user"), company_id=ctx.get("company"),
                     detalhe={"query": ctx["query"], "form": ctx["form"], "referer": ctx.get("referer"),
                              "motivo": ctx.get("motivo")},
                     exc_type=exc_type, situacao=situacao)

    async def _send_page(self, send, rid, code, scope):
        if wants_json(scope):
            body = json.dumps({"ok": False, "detail": f"Algo deu errado. Código: {rid}", "request_id": rid},
                              ensure_ascii=False).encode()
            ctype = b"application/json"
        else:
            tema = (scope.get("session") or {}).get("tema")
            body = error_page(rid, code, tema=tema).encode()
            ctype = b"text/html; charset=utf-8"
        await send({"type": "http.response.start", "status": code,
                    "headers": [(b"content-type", ctype), (b"content-length", str(len(body)).encode()),
                                (b"x-request-id", rid.encode())]})
        await send({"type": "http.response.body", "body": body})


def situacao_4xx(code: int, ctx: dict) -> str:
    """4xx entra como "ignorado" (endereço digitado, robô, dado inválido recusado), exceto 404/405 vindo de um
    link do próprio Mooduo (Referer do mesmo servidor): aí é link quebrado na tela, um bug — entra como "nova"."""
    from urllib.parse import urlsplit

    if code in (404, 405):
        ref = ctx.get("referer") or ""
        try:
            partes = urlsplit(ref)
        except ValueError:
            partes = None
        if partes and partes.netloc and partes.netloc == (ctx.get("host") or "") and partes.path != ctx.get("path"):
            return "nova"
    return "ignorado"


def _dado_invalido(exc: BaseException) -> bool:
    """Regra de negócio recusada na tela (ValueError e as exceções de domínio que herdam dela).
    Filtro/manifesto inválido é erro de programação, não do usuário: continua "nova".
    Duplicidade/formato que o banco recusou e a tela explica com mensagem própria (CPF/CNPJ já cadastrado, código
    de produto repetido, NCM fora do formato...) também é dado do usuário. Restrição sem mensagem própria cai no texto
    genérico e continua "nova": pode ser bug."""
    from psycopg import errors as pgerr

    from ..modules.manifest import ManifestError
    from ..orm.domain import DomainError

    if isinstance(exc, (pgerr.UniqueViolation, pgerr.CheckViolation)):
        from .app import MENSAGENS_GENERICAS, _friendly_error

        msg = _friendly_error(exc)
        return bool(msg) and msg not in MENSAGENS_GENERICAS
    return isinstance(exc, ValueError) and not isinstance(exc, (DomainError, ManifestError))


def note_handled_error(exc: BaseException, message: str, *, nivel: str = "warning") -> str | None:
    """Erro tratado na tela ("Não foi salvo: ..."): vai para o log e para o banco. Devolve o código."""
    ctx = request_ctx.get() or {}
    is_bug = nivel == "error"
    tb = "".join(traceback.format_exception(exc)) if is_bug else None
    logging.getLogger("mooduo.web").log(
        logging.ERROR if is_bug else logging.WARNING, "não salvo: %s (%s: %s)", message, type(exc).__name__, exc,
        exc_info=exc if is_bug else None, extra={"form": ctx.get("form"), "event": "handled"})
    if ctx:
        ctx["recorded"] = True
    record_error(origem="server", nivel=nivel, mensagem=f"{message} [{type(exc).__name__}: {exc}]"[:4000],
                 traceback=tb, caminho=ctx.get("path"), metodo=ctx.get("method"), http_status=None,
                 request_id=ctx.get("request_id"), user_id=ctx.get("user_id"), user_login=ctx.get("user"),
                 company_id=ctx.get("company"), detalhe={"query": ctx.get("query"), "form": ctx.get("form")},
                 exc_type=type(exc).__name__,
                 situacao="ignorado" if not is_bug and _dado_invalido(exc) else "nova")
    return ctx.get("request_id")
