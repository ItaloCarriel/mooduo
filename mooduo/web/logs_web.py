"""Logs de erro: recebe os erros do navegador e mostra Configurações › Técnico › Logs de erro.

* ``POST /api/log/client``  — erros de JavaScript (window.onerror, promessas, fetch que falhou)
* ``GET  /api/log/erros?since=6h``  — exporta em JSON (só administradores)
* ``/configuracoes/tecnico/logs``    — lista com filtros, detalhe e "marcar como corrigido"
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..applog import file_entries, parse_since, record_error, recent_errors, request_ctx
from .app import NotLogged, db, load_context, render, toast

router = APIRouter()
BASE = "/configuracoes/tecnico/logs"
PAGE = 80
clog = logging.getLogger("mooduo.client")

# Limite simples por minuto: um navegador em laço de erro não enche o banco. Quem está logado conta por usuário
# (vários caixas atrás do mesmo IP não se atrapalham); sem login (tela de entrar, página de erro) conta por IP e
# com teto menor, porque qualquer um alcança esse endereço.
_HITS: dict[str, deque] = defaultdict(deque)
MAX_PER_MIN = 30
MAX_PER_MIN_SEM_LOGIN = 10
MAX_CORPO = 64 * 1024          # bytes: mensagem + pilha já cortadas no navegador cabem com folga
_MAX_CHAVES = 5000


def _rate_ok(chave: str, limite: int = MAX_PER_MIN) -> bool:
    now = time.monotonic()
    if len(_HITS) > _MAX_CHAVES:          # não deixa o dicionário crescer para sempre
        for k in [k for k, q in _HITS.items() if not q or now - q[-1] > 60]:
            del _HITS[k]
    q = _HITS[chave]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limite:
        return False
    q.append(now)
    return True


def _mesma_origem(request: Request) -> bool:
    """O log só aceita o que vem das próprias telas do Mooduo (o navegador manda Origin no POST)."""
    from urllib.parse import urlsplit

    origem = request.headers.get("origin")
    if not origem or origem == "null":
        return True                       # sendBeacon de página antiga ou cliente sem Origin: o limite segura
    return urlsplit(origem).netloc.lower() == (request.headers.get("host") or "").lower()


# Consultas de fundo (indicador on-line/off-line): 502/503/504 nelas vem do proxy de borda/túnel quando o app reinicia
# ou a conexão pisca; o pedido nem chega ao app (não há linha no log HTTP). Mesma lista de mooduo.js (BACKGROUND_POLL).
_CONSULTAS_DE_FUNDO = ("/api/sync-status", "/health")
_STATUS_DE_GATEWAY = {502, 503, 504}


def _host(url: str | None) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(str(url or "").strip()).netloc.lower()
    except ValueError:
        return ""


def ruido_do_navegador(data: dict, host_do_app: str | None) -> str | None:
    """Motivo para não registrar o erro do navegador, ou None (registra).

    * recurso de outra origem que não carregou (beacon do Cloudflare Web Analytics injetado pela borda, extensões,
      bloqueadores de anúncio): não é código do Mooduo e não há o que corrigir;
    * ``Script error.`` sem arquivo: o navegador esconde o detalhe de script de outra origem;
    * 502/503/504 numa consulta de fundo (``/api/sync-status``, ``/health``): reinício ou piscada do túnel.
    """
    kind = str(data.get("kind") or "")
    msg = str(data.get("message") or "")
    if kind == "resource":
        url = msg.split(":", 1)[1] if ":" in msg else ""
        recurso = _host(url)
        proprios = {h for h in (str(host_do_app or "").lower(), _host(data.get("url"))) if h}
        if recurso and proprios and recurso not in proprios:
            return "recurso de outra origem"
    if kind == "error" and msg.strip() == "Script error." and not data.get("source") and not data.get("stack"):
        return "script de outra origem"
    if kind == "fetch" and isinstance(data.get("fetch"), dict):
        f = data["fetch"]
        caminho = str(f.get("url") or "").split("#")[0].split("?")[0]
        if "://" in caminho:
            from urllib.parse import urlsplit

            caminho = urlsplit(caminho).path
        if _inteiro(f.get("status")) in _STATUS_DE_GATEWAY and caminho in _CONSULTAS_DE_FUNDO:
            return "gateway em consulta de fundo"
    return None


def _inteiro(v) -> int | None:
    try:
        return int(v) if v is not None and str(v).strip() != "" else None
    except (TypeError, ValueError):
        return None


def _s(v, n: int) -> str | None:
    if v is None:
        return None
    return str(v)[:n]


@router.post("/api/log/client")
async def log_client(request: Request):
    ip = request.client.host if request.client else "?"
    if not _mesma_origem(request):
        return JSONResponse({"ok": False, "detail": "origem não aceita"}, status_code=403)
    uid = request.session.get("uid")
    chave, limite = (f"u:{uid}", MAX_PER_MIN) if uid else (f"ip:{ip}", MAX_PER_MIN_SEM_LOGIN)
    if not _rate_ok(chave, limite):
        return JSONResponse({"ok": False, "detail": "muitos erros"}, status_code=429)
    try:
        if int(request.headers.get("content-length") or 0) > MAX_CORPO:
            return JSONResponse({"ok": False, "detail": "erro grande demais"}, status_code=413)
        corpo = await request.body()
        if len(corpo) > MAX_CORPO:
            return JSONResponse({"ok": False, "detail": "erro grande demais"}, status_code=413)
        import json

        data = json.loads(corpo)
        if not isinstance(data, dict):
            raise ValueError
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": "JSON inválido"}, status_code=400)
    motivo = ruido_do_navegador(data, request.headers.get("host"))
    if motivo:
        clog.debug("erro do navegador ignorado (%s): %s", motivo, _s(data.get("message"), 300))
        return {"ok": True, "ignorado": motivo}
    rc = request_ctx.get() or {}
    kind = _s(data.get("kind"), 40) or "error"
    msg = _s(data.get("message"), 2000) or "(sem mensagem)"
    stack = _s(data.get("stack"), 20000)
    page = _s(data.get("url"), 1000) or request.headers.get("referer")
    from urllib.parse import urlsplit

    path = urlsplit(page).path if page else None
    detalhe = {"tipo": kind, "pagina": page, "arquivo": _s(data.get("source"), 500), "linha": _inteiro(data.get("line")),
               "coluna": _inteiro(data.get("col")), "navegador": _s(request.headers.get("user-agent"), 300),
               "fetch": data.get("fetch") if isinstance(data.get("fetch"), dict) else None}
    clog.error("erro no navegador (%s): %s", kind, msg,
               extra={"event": "client", "page": page, "stack": stack, "detalhe": detalhe})
    rid = record_error(origem="client", nivel="error", mensagem=f"[{kind}] {msg}", traceback=stack, caminho=path,
                       request_id=rc.get("request_id"), user_id=uid, company_id=request.session.get("company_id"),
                       detalhe=detalhe)
    return {"ok": True, "id": rid, "request_id": rc.get("request_id")}


# --------------------------------------------------------------------------- administração
def _admin(request: Request) -> dict | None:
    ctx = load_context(request)
    if not ctx["user"].get("is_developer"):
        toast(request, "error", "Só desenvolvedores veem os logs de erro.")
        return None
    return ctx


@router.get("/api/log/erros")
def api_erros(request: Request, since: str = "6h", situacao: str = "nova", nivel: str = "", origem: str = "",
              arquivos: int = 0):
    try:
        ctx = load_context(request)
    except NotLogged:
        return JSONResponse({"ok": False, "detail": "faça login"}, status_code=401)
    if not ctx["user"].get("is_developer"):
        return JSONResponse({"ok": False, "detail": "só desenvolvedores"}, status_code=403)
    try:
        t = parse_since(since)
    except ValueError as exc:
        return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
    with db.init_pool().connection() as conn:
        errs = recent_errors(conn, t, situacao=None if situacao == "todas" else situacao, nivel=nivel or None,
                             origem=origem or None)
    out = {"ok": True, "desde": t.isoformat(timespec="seconds"), "erros": errs}
    if arquivos:
        out["linhas"] = file_entries(t)
    return JSONResponse(out)


FILTROS = {"nova": "Novos", "corrigida": "Corrigidos", "ignorado": "Ignorados", "todas": "Todos"}
PERIODOS = [("1h", "Última hora"), ("6h", "Últimas 6 horas"), ("24h", "Últimas 24 horas"), ("7d", "Últimos 7 dias"),
            ("30d", "Últimos 30 dias"), ("3650d", "Tudo")]


@router.get(BASE, response_class=HTMLResponse)
def logs(request: Request, situacao: str = "nova", nivel: str = "", origem: str = "", since: str = "7d",
         q: str = ""):
    ctx = _admin(request)
    if ctx is None:
        return RedirectResponse("/configuracoes", status_code=303)
    try:
        t = parse_since(since)
    except ValueError:
        since, t = "7d", parse_since("7d")
    with db.init_pool().connection() as conn:
        items = recent_errors(conn, t, situacao=None if situacao == "todas" else situacao, nivel=nivel or None,
                              origem=origem or None, limit=2000)
        counts = dict(conn.execute("SELECT situacao, count(*) FROM mooduo_log_erro GROUP BY 1").fetchall())
    ql = q.strip().lower()
    if ql:
        items = [e for e in items if ql in (e["mensagem"] or "").lower() or ql in (e["caminho"] or "").lower()
                 or ql in (e["request_id"] or "").lower() or ql in (e["user_login"] or "").lower()]
    from .busca import Busca

    bc = Busca(request, items, textos=lambda e: "", livre=True, reservados=["_"],
               extrator=lambda e: {k: e.get(k) for k in ("mensagem", "caminho", "metodo", "nivel", "origem", "situacao",
                                                         "http_status", "ocorrencias", "user_login", "request_id")})
    bc.grupo_campos = []
    items = bc.rows
    try:
        off = max(0, int(request.query_params.get("offset") or 0))
    except ValueError:
        off = 0
    return render(request, "tecnico_logs.html", ctx, busca=bc, cond_facets=bc.facets, items=items[off:off + PAGE], total=len(items), offset=off,
                  limit=PAGE, q=q, situacao=situacao, nivel=nivel, origem=origem, since=since, counts=counts,
                  FILTROS=FILTROS, PERIODOS=PERIODOS, BASE=BASE)


@router.get(BASE + "/{eid:int}", response_class=HTMLResponse)
def log_detalhe(request: Request, eid: int):
    ctx = _admin(request)
    if ctx is None:
        return RedirectResponse("/configuracoes", status_code=303)
    from ..applog import COLS

    with db.init_pool().connection() as conn:
        row = conn.execute(f"SELECT {', '.join(COLS)}, corrigida_em, corrigida_por, fingerprint "
                           "FROM mooduo_log_erro WHERE id=%s", (eid,)).fetchone()
    if not row:
        toast(request, "error", "Esse erro não existe mais.")
        return RedirectResponse(BASE, status_code=303)
    e = dict(zip((*COLS, "corrigida_em", "corrigida_por", "fingerprint"), row))
    return render(request, "tecnico_log.html", ctx, e=e, BASE=BASE)


@router.post(BASE + "/corrigir")
async def log_corrigir(request: Request):
    ctx = _admin(request)
    if ctx is None:
        return RedirectResponse("/configuracoes", status_code=303)
    form = await request.form()
    ids = [int(x) for x in form.getlist("ids") if str(x).isdigit()]
    reabrir = form.get("reabrir") == "1"
    ignorar = form.get("ignorar") == "1" and not reabrir
    nxt = form.get("next") or BASE
    if not nxt.startswith("/"):
        nxt = BASE
    if not ids:
        toast(request, "error", "Selecione ao menos um erro.")
        return RedirectResponse(nxt, status_code=303)
    with db.init_pool().connection() as conn:
        if reabrir:
            # reabrir só se não houver outro "novo" igual (o índice único não deixa dois)
            n = conn.execute(
                """UPDATE mooduo_log_erro e SET situacao='nova', corrigida_em=NULL, corrigida_por=NULL
                    WHERE id = ANY(%s) AND situacao IN ('corrigida', 'ignorado') AND NOT EXISTS (
                      SELECT 1 FROM mooduo_log_erro o WHERE o.fingerprint = e.fingerprint AND o.situacao='nova')""",
                (ids,)).rowcount
        elif ignorar:
            # não é bug: sai da fila de revisão; se repetir, soma no ignorado (não volta como novo)
            n = conn.execute(
                """UPDATE mooduo_log_erro SET situacao='ignorado', corrigida_em=now(), corrigida_por=%s
                    WHERE id = ANY(%s) AND situacao IN ('nova', 'corrigida')""", (ctx["user"]["login"], ids)).rowcount
        else:
            n = conn.execute(
                """UPDATE mooduo_log_erro SET situacao='corrigida', corrigida_em=now(), corrigida_por=%s
                    WHERE id = ANY(%s) AND situacao='nova'""", (ctx["user"]["login"], ids)).rowcount
        conn.commit()
    if reabrir:
        toast(request, "success", f"{n} erro(s) reaberto(s).")
    elif ignorar:
        toast(request, "success", f"{n} erro(s) ignorado(s). Se repetir, soma no ignorado e não volta para Novos.")
    else:
        toast(request, "success", f"{n} erro(s) marcado(s) como corrigido(s). Se voltar a acontecer, aparece de novo.")
    return RedirectResponse(nxt, status_code=303)
