"""Interface web (pt-BR, renderizada no servidor) + API JSON do nó local."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg import errors as pgerr
from starlette.middleware.sessions import SessionMiddleware

from .. import __version__, db
from ..config import settings
from ..modules.installer import import_models, module_overview
from ..orm import AccessError, DomainError, Filter
from ..security import verify_password

log = logging.getLogger("mooduo.web")
HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))

# Último resultado do relay (para o indicador de sincronização)
relay_state: dict = {"last_run": None, "last_error": None, "last_ok": None}

EVENT_LABELS = {
    "core.produto.criado": "Produto cadastrado",
    "core.produto.alterado": "Produto alterado",
    "core.produto.arquivado": "Produto arquivado",
    "core.parceiro.criado": "Cliente cadastrado",
    "core.parceiro.alterado": "Cliente alterado",
}
STATUS_LABELS = {
    "pending": "Aguardando envio",
    "sending": "Enviando",
    "acked": "Na nuvem",
    "rejected": "Recusado pela nuvem",
    "dead": "Parado — precisa de atenção",
}


def plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


templates.env.globals.update(EVENT_LABELS=EVENT_LABELS, STATUS_LABELS=STATUS_LABELS, plural=plural,
                             version=__version__)


def brl(v) -> str:
    try:
        s = f"{Decimal(v):,.2f}"
    except (InvalidOperation, TypeError):
        return str(v)
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


templates.env.filters["brl"] = brl


def fmt_dt(v) -> str:
    if not v:
        return ""
    from zoneinfo import ZoneInfo

    return v.astimezone(ZoneInfo("America/Manaus")).strftime("%d/%m/%Y %H:%M")


templates.env.filters["dt"] = fmt_dt


# ---------------------------------------------------------------------------
def _relay_loop(interval: int, stop: threading.Event) -> None:
    from ..addons.mooduo_sync.models import relay_once

    while not stop.wait(interval):
        run_relay(relay_once)


def run_relay(relay_once=None) -> dict:
    if relay_once is None:
        from ..addons.mooduo_sync.models import relay_once
    try:
        with db.init_pool().connection() as conn:
            res = relay_once(conn, settings.cloud_url)
    except Exception as exc:  # noqa: BLE001
        res = {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0, "erro": str(exc)}
    relay_state["last_run"] = time.time()
    relay_state["last_error"] = res.get("erro")
    if not res.get("erro"):
        relay_state["last_ok"] = time.time()
    return res


@asynccontextmanager
async def lifespan(app: FastAPI):
    import_models(["mooduo_core", "mooduo_sync"])
    db.init_pool()
    stop = threading.Event()
    if settings.relay_interval_seconds > 0:
        threading.Thread(target=_relay_loop, args=(settings.relay_interval_seconds, stop), daemon=True).start()
    yield
    stop.set()
    db.close_pool()


app = FastAPI(title="Mooduo", version=__version__, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", max_age=60 * 60 * 12)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")


# ---------------------------------------------------------------------------
# Sessão / contexto de empresa
# ---------------------------------------------------------------------------
class NotLogged(Exception):
    pass


@app.exception_handler(NotLogged)
async def _not_logged(request: Request, exc: NotLogged):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "faça login"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


def load_context(request: Request) -> dict:
    uid = request.session.get("uid")
    if not uid:
        raise NotLogged()
    with db.init_pool().connection() as conn:
        user = conn.execute("SELECT id, login, nome, company_id FROM core_user WHERE id=%s AND ativo",
                            (uid,)).fetchone()
        if not user:
            request.session.clear()
            raise NotLogged()
        companies = conn.execute(
            """SELECT c.id, coalesce(c.nome_fantasia, c.razao_social), c.cnpj, c.segmento
                 FROM core_user_company uc JOIN core_company c ON c.id = uc.company_id
                WHERE uc.user_id = %s AND c.ativo ORDER BY 2""",
            (uid,),
        ).fetchall()
    allowed = [c[0] for c in companies]
    active = request.session.get("company_id")
    active = uuid.UUID(active) if active else user[3]
    if active not in allowed:
        active = user[3] if user[3] in allowed else allowed[0]
    show_all = bool(request.session.get("show_all")) and len(allowed) > 1
    visible = allowed if show_all else [active]
    return {
        "user": {"id": user[0], "login": user[1], "nome": user[2]},
        "companies": [{"id": c[0], "nome": c[1], "cnpj": c[2], "segmento": c[3]} for c in companies],
        "company_id": active,
        "company_ids": visible,
        "all_company_ids": allowed,
        "show_all": show_all,
        "active_company": next(c for c in companies if c[0] == active)[1],
    }


def env_of(ctx: dict):
    return db.pooled_env(user_id=ctx["user"]["id"], company_id=ctx["company_id"], company_ids=ctx["company_ids"])


def sync_status(ctx: dict) -> dict:
    """Texto calmo para o indicador de sincronização (sempre visível)."""
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                         ("{" + ",".join(map(str, ctx["company_ids"])) + "}",))
            pending = conn.execute("SELECT count(*) FROM sync_outbox WHERE status IN ('pending','sending')").fetchone()[0]
            problems = conn.execute("SELECT count(*) FROM sync_outbox WHERE status IN ('rejected','dead')").fetchone()[0]
    offline = bool(relay_state.get("last_error"))
    if pending == 0 and problems == 0:
        return {"kind": "ok", "title": "Tudo sincronizado", "detail": "Seus dados estão em dia com a nuvem.",
                "pending": 0, "problems": 0}
    if problems and not pending:
        return {"kind": "error", "title": plural(problems, "registro precisa", "registros precisam") + " de atenção",
                "detail": "A nuvem recusou alguns envios. Veja em Sincronização.", "pending": 0, "problems": problems}
    text = plural(pending, "registro aguardando envio", "registros aguardando envio")
    if offline:
        return {"kind": "local", "title": "Operando local", "detail": text + ". Envio automático quando a internet voltar.",
                "pending": pending, "problems": problems}
    return {"kind": "syncing", "title": text, "detail": "Será enviado para a nuvem em instantes.",
            "pending": pending, "problems": problems}


def render(request: Request, name: str, ctx: dict | None, **kw):
    toast = request.session.pop("toast", None)
    data = {"request": request, "ctx": ctx, "toast": toast, **kw}
    if ctx:
        data["sync"] = sync_status(ctx)
    return templates.TemplateResponse(request, name, data)


def toast(request: Request, kind: str, text: str) -> None:
    request.session["toast"] = {"kind": kind, "text": text}


def friendly_error(exc: Exception) -> str:
    if isinstance(exc, pgerr.UniqueViolation):
        d = str(exc.diag.constraint_name or "")
        if "sku" in d or "produto" in d:
            return "Já existe um produto com esse SKU nesta empresa. Use outro SKU."
        if "parceiro" in d:
            return "Já existe um cliente com esse CPF/CNPJ. Procure-o na lista."
        return "Esse registro já existe."
    if isinstance(exc, pgerr.CheckViolation):
        d = str(exc.diag.constraint_name or "")
        if "ncm" in d:
            return "O NCM precisa ter 8 números, sem pontos. Ex.: 09012100."
        if "cpf_cnpj" in d:
            return "CPF precisa ter 11 números e CNPJ 14 números, sem pontos ou traços."
        if "preco" in d:
            return "O preço não pode ser negativo."
        return "Algum campo está com formato inválido. Confira e tente de novo."
    if isinstance(exc, pgerr.InsufficientPrivilege):
        return "Você não tem acesso a essa empresa."
    if isinstance(exc, AccessError):
        return "Você não tem acesso a essa empresa. Troque a empresa no topo da tela."
    if isinstance(exc, (ValueError, DomainError)):
        return str(exc)
    log.exception("erro inesperado")
    return "Não foi possível salvar. Tente de novo; se continuar, fale com o suporte."


def only_digits(s: str | None) -> str | None:
    d = "".join(ch for ch in (s or "") if ch.isdigit())
    return d or None


def parse_price(s: str | None) -> Decimal:
    s = (s or "0").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s or "0")
    except InvalidOperation:
        raise ValueError("Preço inválido. Use números, por exemplo 29,90.") from None


# ---------------------------------------------------------------------------
# Rotas: autenticação e empresa
# ---------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html", None)


@app.post("/login")
def login(request: Request, login: str = Form(...), senha: str = Form(...)):
    with db.init_pool().connection() as conn:
        row = conn.execute("SELECT id, password_hash, company_id FROM core_user WHERE login=%s AND ativo",
                           (login.strip().lower(),)).fetchone()
    if not row or not verify_password(senha, row[1]):
        toast(request, "error", "Usuário ou senha incorretos. Confira e tente de novo.")
        return RedirectResponse("/login", status_code=303)
    request.session.clear()
    request.session.update({"uid": str(row[0]), "company_id": str(row[2])})
    return RedirectResponse("/", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.post("/empresa")
def switch_company(request: Request, company_id: str = Form(...), show_all: str | None = Form(None),
                   next: str = Form("/")):
    ctx = load_context(request)
    cid = uuid.UUID(company_id)
    if cid not in ctx["all_company_ids"]:
        raise HTTPException(403, "empresa não permitida")
    request.session["company_id"] = str(cid)
    request.session["show_all"] = bool(show_all)
    nome = [c["nome"] for c in ctx["companies"] if c["id"] == cid][0]
    toast(request, "success", f"Agora você está em {nome}." if not show_all else
          f"Criando em {nome} e vendo todas as suas empresas.")
    target = next if next.startswith("/") and not next.startswith("//") else "/"
    return RedirectResponse(target, status_code=303)


# ---------------------------------------------------------------------------
# Início
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        n_prod = env["core.produto"].search_count()
        n_cli = env["core.parceiro"].search_count()
        n_shared = env["core.produto"].search_count(Filter.is_null("company_id"))
        mods = [r[0] for r in env.conn.execute(
            "SELECT name FROM mooduo_module_state WHERE state='installed' ORDER BY installed_at")]
    return render(request, "home.html", ctx, n_prod=n_prod, n_cli=n_cli, n_shared=n_shared, mods=mods)


# ---------------------------------------------------------------------------
# Produtos
# ---------------------------------------------------------------------------
@app.get("/produtos", response_class=HTMLResponse)
def produtos(request: Request, q: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        dom = Filter.TRUE
        if q.strip():
            dom = Filter.or_(Filter.ilike("nome", q.strip()), Filter.ilike("sku", q.strip()))
        prods = env["core.produto"].search(dom, limit=500)
        names = {c["id"]: c["nome"] for c in ctx["companies"]}
    return render(request, "produtos.html", ctx, produtos=prods, q=q, names=names)


@app.get("/produtos/novo", response_class=HTMLResponse)
def produto_novo(request: Request):
    ctx = load_context(request)
    return render(request, "produto_form.html", ctx, form={})


@app.post("/produtos")
def produto_criar(request: Request, nome: str = Form(""), sku: str = Form(""), preco: str = Form(""),
                  ncm: str = Form(""), compartilhar: str | None = Form(None), gtin: str = Form(""),
                  uom: str = Form("un")):
    ctx = load_context(request)
    form = dict(nome=nome, sku=sku, preco=preco, ncm=ncm, compartilhar=compartilhar, gtin=gtin, uom=uom)
    try:
        if not nome.strip() or not sku.strip():
            raise ValueError("Preencha o nome e o SKU do produto.")
        with env_of(ctx) as env:
            p = env["core.produto"].create({
                "nome": nome.strip(), "sku": sku.strip().upper(), "preco_base": parse_price(preco),
                "ncm": only_digits(ncm), "gtin": only_digits(gtin), "uom": (uom or "un").strip(),
                "shared": bool(compartilhar),
            })
            label = p.display_name
    except Exception as exc:  # noqa: BLE001
        return render(request, "produto_form.html", ctx, form=form, error=friendly_error(exc))
    toast(request, "success", f"Produto {label} salvo.")
    return RedirectResponse("/produtos", status_code=303)


@app.get("/produtos/lote", response_class=HTMLResponse)
def produto_lote_page(request: Request):
    ctx = load_context(request)
    return render(request, "produto_lote.html", ctx, texto="")


@app.post("/produtos/lote")
def produto_lote(request: Request, texto: str = Form("")):
    ctx = load_context(request)
    try:
        rows = []
        for i, line in enumerate([ln for ln in texto.splitlines() if ln.strip()], start=1):
            parts = [p.strip() for p in line.split(";")]
            if len(parts) < 3:
                raise ValueError(f"Linha {i}: use o formato SKU; Nome; Preço.")
            rows.append({"sku": parts[0].upper(), "nome": parts[1], "preco_base": parse_price(parts[2]),
                         "ncm": only_digits(parts[3]) if len(parts) > 3 else None})
        if not rows:
            raise ValueError("Cole pelo menos uma linha no formato SKU; Nome; Preço.")
        with env_of(ctx) as env:
            env["core.produto"].create_batch(rows)
    except Exception as exc:  # noqa: BLE001
        return render(request, "produto_lote.html", ctx, texto=texto,
                      error=friendly_error(exc) + " Nada foi salvo.")
    toast(request, "success", f"{plural(len(rows), 'produto salvo', 'produtos salvos')} de uma vez.")
    return RedirectResponse("/produtos", status_code=303)


@app.post("/produtos/{pid}/arquivar")
def produto_arquivar(request: Request, pid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            p = env["core.produto"].browse([pid])
            if not p:
                raise AccessError("produto inacessível")
            nome = p.nome
            p.archive()
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse("/produtos", status_code=303)
    toast(request, "success", f"{nome} foi arquivado.")
    return RedirectResponse("/produtos", status_code=303)


# ---------------------------------------------------------------------------
# Clientes
# ---------------------------------------------------------------------------
@app.get("/clientes", response_class=HTMLResponse)
def clientes(request: Request, q: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        dom = Filter.TRUE
        if q.strip():
            dom = Filter.or_(Filter.ilike("nome", q.strip()), Filter.ilike("cpf_cnpj", only_digits(q) or q.strip()))
        cli = env["core.parceiro"].search(dom, limit=500)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    return render(request, "clientes.html", ctx, clientes=cli, q=q, names=names)


@app.get("/clientes/novo", response_class=HTMLResponse)
def cliente_novo(request: Request):
    ctx = load_context(request)
    return render(request, "cliente_form.html", ctx, form={})


@app.post("/clientes")
def cliente_criar(request: Request, nome: str = Form(""), cpf_cnpj: str = Form(""), telefone: str = Form(""),
                  email: str = Form(""), compartilhar: str | None = Form(None)):
    ctx = load_context(request)
    form = dict(nome=nome, cpf_cnpj=cpf_cnpj, telefone=telefone, email=email, compartilhar=compartilhar)
    try:
        if not nome.strip():
            raise ValueError("Preencha o nome do cliente.")
        with env_of(ctx) as env:
            c = env["core.parceiro"].create({
                "nome": nome.strip(), "cpf_cnpj": only_digits(cpf_cnpj), "telefone": telefone.strip() or None,
                "email": email.strip() or None, "shared": bool(compartilhar),
            })
            label = c.display_name
    except Exception as exc:  # noqa: BLE001
        return render(request, "cliente_form.html", ctx, form=form, error=friendly_error(exc))
    toast(request, "success", f"Cliente {label} salvo.")
    return RedirectResponse("/clientes", status_code=303)


# ---------------------------------------------------------------------------
# Sincronização (outbox)
# ---------------------------------------------------------------------------
@app.get("/sincronizacao", response_class=HTMLResponse)
def sincronizacao(request: Request, ver: str = "pendentes"):
    ctx = load_context(request)
    with env_of(ctx) as env:
        dom = Filter.in_("status", ["pending", "sending"]) if ver == "pendentes" else Filter.TRUE
        events = env["sync.outbox"].search(dom, limit=200)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    return render(request, "sincronizacao.html", ctx, events=events, ver=ver, names=names,
                  relay=relay_state, cloud_url=settings.cloud_url)


@app.post("/sincronizacao/enviar")
def sincronizar_agora(request: Request):
    load_context(request)
    res = run_relay()
    if res.get("erro"):
        toast(request, "info", "Operando local: sem conexão com a nuvem agora. Seus dados estão salvos aqui e "
                                "serão enviados sozinhos quando a conexão voltar.")
    elif res["enviados"] == 0:
        toast(request, "success", "Nada para enviar: tudo já está na nuvem.")
    else:
        ok = res["acked"] + res["duplicate"]
        msg = f"{plural(ok, 'registro enviado', 'registros enviados')} para a nuvem."
        if res["rejected"]:
            toast(request, "error", msg + f" {res['rejected']} recusado(s): veja os detalhes abaixo.")
        else:
            toast(request, "success", msg)
    return RedirectResponse("/sincronizacao", status_code=303)


# ---------------------------------------------------------------------------
# Módulos
# ---------------------------------------------------------------------------
@app.get("/modulos", response_class=HTMLResponse)
def modulos(request: Request):
    ctx = load_context(request)
    with db.init_pool().connection() as conn:
        mods = module_overview(conn, settings.addons_path)
    return render(request, "modulos.html", ctx, mods=mods)


# ---------------------------------------------------------------------------
# Saúde e API JSON
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    t0 = time.perf_counter()
    try:
        with db.init_pool().connection() as conn:
            pg = conn.execute("SHOW server_version").fetchone()[0]
            mods = conn.execute("SELECT count(*) FROM mooduo_module_state WHERE state='installed'").fetchone()[0]
            node = conn.execute("SELECT nome, tag FROM core_node LIMIT 1").fetchone()
        return {"status": "ok", "version": __version__, "postgres": pg, "modules_installed": mods,
                "node": {"nome": node[0], "tag": node[1]} if node else None,
                "relay": {"last_error": relay_state["last_error"]},
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    except psycopg.Error as exc:
        return JSONResponse({"status": "error", "detail": str(exc)}, status_code=503)


def _jsonable(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        d = {}
        for k, v in r.items():
            if isinstance(v, (bytes, memoryview)):
                v = bytes(v).hex()
            elif isinstance(v, (uuid.UUID, Decimal)):
                v = str(v)
            elif hasattr(v, "isoformat"):
                v = v.isoformat()
            d[k] = v
        out.append(d)
    return out


@app.get("/api/sync-status")
def api_sync_status(request: Request):
    return sync_status(load_context(request))


@app.get("/api/outbox")
def api_outbox(request: Request, status: str = "pending", limit: int = 100):
    ctx = load_context(request)
    with env_of(ctx) as env:
        dom = Filter.TRUE if status == "all" else Filter.eq("status", status)
        return {"events": _jsonable(env["sync.outbox"].search(dom, limit=min(limit, 500)).read())}


@app.get("/api/produtos")
def api_produtos(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        return {"produtos": _jsonable(env["core.produto"].search().read())}


@app.post("/api/produtos")
async def api_produtos_criar(request: Request):
    """Criação em lote: corpo = lista de produtos. Tudo ou nada."""
    ctx = load_context(request)
    body = await request.json()
    if not isinstance(body, list):
        raise HTTPException(422, "envie uma lista de produtos")
    try:
        with env_of(ctx) as env:
            rs = env["core.produto"].create_batch(body)
            return JSONResponse({"criados": _jsonable(rs.read())}, status_code=201)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, friendly_error(exc)) from exc


@app.get("/api/modulos")
def api_modulos():
    with db.init_pool().connection() as conn:
        return {"modulos": module_overview(conn, settings.addons_path)}
