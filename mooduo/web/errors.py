"""Middleware de erros: id da requisição, log de 4xx/5xx e página amigável.

Fica dentro do SessionMiddleware (lê ``scope["session"]`` para saber o usuário e
a empresa). Não depende do app: o stub de nuvem usa o mesmo, sem banco.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
import time
import traceback
import urllib.parse

from starlette.concurrency import run_in_threadpool

from ..applog import mask, record_error, request_ctx

log = logging.getLogger("mooduo.http")
MAX_BODY = 256 * 1024
# 4xx que fazem parte do fluxo normal (consulta CNPJ/CEP que não achou, login, etc.): só vão para o app.log
QUIET_PREFIXES = ("/static/", "/design/", "/favicon", "/api/br/", "/api/log/", "/health", "/apple-touch")
QUIET_STATUS = {401}

PAGE = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Mooduo</title><link rel="stylesheet" href="/static/mooduo.css">
<style>
 body{{font-family:Inter,system-ui,sans-serif;background:#f6f7f9;color:#1f2933;margin:0}}
 .o-error-page{{max-width:520px;margin:12vh auto;padding:32px;background:#fff;border-radius:12px;
   box-shadow:0 1px 3px rgba(0,0,0,.08);text-align:center}}
 .o-error-page h1{{font-size:22px;margin:0 0 8px}} .o-error-page p{{color:#52606d;line-height:1.5}}
 .o-error-code{{display:inline-block;font:600 18px/1.2 ui-monospace,monospace;letter-spacing:.08em;
   background:#f1f3f5;border-radius:8px;padding:8px 14px;margin:8px 0 16px;user-select:all}}
 .o-error-page a{{display:inline-block;margin:0 6px;color:#714b67;font-weight:600;text-decoration:none}}
</style></head>
<body><main class="o-error-page" data-request-id="{rid}">
<h1>{title}</h1>
<p>{text}</p>
<div class="o-error-code">Código: {rid}</div>
<p class="o-muted">Se precisar de ajuda, informe este código ao suporte.</p>
<p><a href="javascript:history.back()">Voltar</a><a href="/">Ir para o início</a></p>
</main></body></html>"""


def new_request_id() -> str:
    return secrets.token_hex(4).upper()


def error_page(rid: str, status: int = 500, motivo: str = "") -> str:
    if status == 404:
        title, text = "Página não encontrada", "O endereço não existe ou o registro foi removido."
    elif status == 403:
        title, text = "Sem acesso", motivo or "Você não tem acesso a esta página."
    else:
        title, text = f"Algo deu errado. Código: {rid}", \
            "Não conseguimos concluir esta ação. O erro foi registrado e será corrigido."
    return PAGE.format(title=html.escape(title), text=html.escape(text), rid=html.escape(rid))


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
        qs = scope.get("query_string", b"").decode("latin-1")
        ctx = {"request_id": rid, "method": scope.get("method"), "path": scope.get("path"),
               "query": qs or None, "user": None, "user_id": sess.get("uid"), "company": sess.get("company_id"),
               "form": None, "recorded": False}
        token = request_ctx.set(ctx)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        ctx["referer"], ctx["host"] = headers.get("referer"), headers.get("host")
        ctype = headers.get("content-type", "")

        # Guarda o corpo dos formulários (pequenos) para o log e devolve-o intacto ao app.
        body_msgs: list = []
        if self.capture_body and scope.get("method") in ("POST", "PUT", "PATCH", "DELETE") and (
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

        status = {"code": None, "started": False}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                status["started"] = True
                message.setdefault("headers", [])
                message["headers"] = list(message["headers"]) + [(b"x-request-id", rid.encode())]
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
                log.log(logging.INFO if quiet else logging.WARNING, "%s %s → %s", scope.get("method"), path, code,
                        extra={**extra, "form": None if quiet else ctx["form"]})
                if self.record_db and not quiet and not ctx["recorded"]:
                    await run_in_threadpool(self._record, ctx, "warning", f"HTTP {code} em {path}", None, code, None,
                                            situacao_4xx(code, ctx))
            else:
                log.info("%s %s → %s", scope.get("method"), path, code, extra=extra)
            request_ctx.reset(token)

    def _record(self, ctx, nivel, msg, tb, code, exc_type, situacao="nova"):
        ctx["recorded"] = True
        record_error(origem="server", nivel=nivel, mensagem=msg, traceback=tb, caminho=ctx["path"],
                     metodo=ctx["method"], http_status=code, request_id=ctx["request_id"],
                     user_id=ctx.get("user_id"), user_login=ctx.get("user"), company_id=ctx.get("company"),
                     detalhe={"query": ctx["query"], "form": ctx["form"], "referer": ctx.get("referer")},
                     exc_type=exc_type, situacao=situacao)

    async def _send_page(self, send, rid, code, scope):
        if wants_json(scope):
            body = json.dumps({"ok": False, "detail": f"Algo deu errado. Código: {rid}", "request_id": rid},
                              ensure_ascii=False).encode()
            ctype = b"application/json"
        else:
            body = error_page(rid, code).encode()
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
