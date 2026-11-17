"""Interface web (pt-BR, renderizada no servidor) + API JSON do nó local."""

from __future__ import annotations

import contextvars
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from fastapi import FastAPI, Form, HTTPException, Query, Request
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


# Fuso da empresa ativa (Configurações › Geral), definido a cada página renderizada.
_tz: contextvars.ContextVar[str] = contextvars.ContextVar("mooduo_tz", default="America/Manaus")


def fmt_dt(v) -> str:
    if not v:
        return ""
    from zoneinfo import ZoneInfo

    return v.astimezone(ZoneInfo(_tz.get())).strftime("%d/%m/%Y %H:%M")


templates.env.filters["dt"] = fmt_dt


# ---------------------------------------------------------------------------
def relay_config() -> dict:
    """Endereço, intervalo e lote do envio: Configurações › Sincronização (ou a instalação)."""
    from ..addons.mooduo_settings.models import sync_config

    try:
        with db.init_pool().connection() as conn:
            cfg = sync_config(conn)
    except Exception:  # noqa: BLE001
        cfg = {"cloud_url": settings.cloud_url, "intervalo": settings.relay_interval_seconds, "lote": 500}
    cfg["intervalo"] = max(2, int(cfg["intervalo"] or settings.relay_interval_seconds or 10))
    return cfg


def _relay_loop(interval: int, stop: threading.Event) -> None:
    from ..addons.mooduo_sync.models import relay_once

    # O intervalo é relido a cada volta: mudar em Configurações vale sem reiniciar.
    while not stop.wait(relay_config()["intervalo"]):
        run_relay(relay_once)


def run_relay(relay_once=None) -> dict:
    if relay_once is None:
        from ..addons.mooduo_sync.models import relay_once
    try:
        cfg = relay_config()
        with db.init_pool().connection() as conn:
            res = relay_once(conn, cfg["cloud_url"], batch_size=cfg["lote"])
    except Exception as exc:  # noqa: BLE001
        res = {"enviados": 0, "acked": 0, "duplicate": 0, "rejected": 0, "erro": str(exc)}
    relay_state["last_run"] = time.time()
    relay_state["last_error"] = res.get("erro")
    if not res.get("erro"):
        relay_state["last_ok"] = time.time()
    return res


@asynccontextmanager
async def lifespan(app: FastAPI):
    import_models(["mooduo_core", "mooduo_sync", "mooduo_settings"])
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
# Design System (mooduo_design/: tokens, componentes e ícones do Brand Book)
DESIGN_DIR = HERE.parent.parent / "mooduo_design"
if DESIGN_DIR.is_dir():
    app.mount("/design", StaticFiles(directory=str(DESIGN_DIR)), name="design")
templates.env.globals["has_design"] = DESIGN_DIR.is_dir()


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
        user = conn.execute("SELECT id, login, nome, company_id, is_admin FROM core_user WHERE id=%s AND ativo",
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
        "user": {"id": user[0], "login": user[1], "nome": user[2], "is_admin": bool(user[4])},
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
        _tz.set(company_setting(ctx, "geral.fuso") or "America/Manaus")
        with db.init_pool().connection() as conn:
            data["apps"] = apps_for(installed_modules(conn))
        data["current_app"] = current_app(request.url.path)
    return templates.TemplateResponse(request, name, data)


def company_setting(ctx: dict, key: str):
    """Valor efetivo de uma configuração para a empresa ativa (ou o padrão)."""
    from ..addons.mooduo_settings.models import get_value

    try:
        with env_of(ctx) as env:
            return get_value(env, key)
    except Exception:  # noqa: BLE001 — banco sem o módulo de configurações
        from ..addons.mooduo_settings.models import definition

        return definition(key).default_value()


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
# Apps (menu principal, no estilo do cliente web do Odoo 19)
# ---------------------------------------------------------------------------
# Cada app tem: chave, nome, rota inicial, módulo que o habilita e menus próprios.
# Apps de módulos ainda não instalados aparecem na grade como "Em breve".
APPS: list[dict] = [
    {"key": "catalogo", "name": "Catálogo", "href": "/produtos", "module": "mooduo_core",
     "prefixes": ("/produtos",), "menus": [("Produtos", "/produtos"), ("Cadastrar vários", "/produtos/lote")]},
    {"key": "contatos", "name": "Contatos", "href": "/clientes", "module": "mooduo_core",
     "prefixes": ("/clientes",), "menus": [("Clientes", "/clientes")]},
    {"key": "sincronizacao", "name": "Sincronização", "href": "/sincronizacao", "module": "mooduo_sync",
     "prefixes": ("/sincronizacao",),
     "menus": [("Aguardando envio", "/sincronizacao?ver=pendentes"), ("Histórico", "/sincronizacao?ver=todos")]},
    {"key": "pdv", "name": "PDV Varejo", "module": "mooduo_pos_retail"},
    {"key": "restaurante", "name": "Restaurante", "module": "mooduo_pos_restaurant"},
    {"key": "servicos", "name": "Serviços", "module": "mooduo_service"},
    {"key": "fiscal", "name": "Fiscal", "module": "mooduo_fiscal_br"},
    {"key": "financeiro", "name": "Financeiro", "module": "mooduo_financeiro"},
    {"key": "apps", "name": "Apps", "href": "/modulos", "module": "mooduo_core",
     "prefixes": ("/modulos",), "menus": [("Módulos", "/modulos")]},
    {"key": "configuracoes", "name": "Configurações", "href": "/configuracoes", "module": "mooduo_settings",
     "prefixes": ("/configuracoes",), "menus": [("Configurações", "/configuracoes")]},
]
MODULE_APP = {a["module"]: a["key"] for a in APPS if not a.get("href")}
MODULE_APP.update({"mooduo_core": "catalogo", "mooduo_sync": "sincronizacao", "mooduo_pos_base": "pdv",
                   "mooduo_settings": "configuracoes"})


def installed_modules(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}


def apps_for(installed: set[str]) -> list[dict]:
    out = []
    for a in APPS:
        ready = bool(a.get("href")) and a["module"] in installed
        out.append({**a, "ready": ready})
    return out


def current_app(path: str) -> dict | None:
    for a in APPS:
        if any(path.startswith(p) for p in a.get("prefixes", ())):
            return a
    return None


def url_with(request: Request, **changes) -> str:
    """URL da página atual trocando parâmetros (None remove; listas viram repetidos)."""
    params: dict[str, list[str]] = {}
    for k, v in request.query_params.multi_items():
        params.setdefault(k, []).append(v)
    for k, v in changes.items():
        if v is None or v == [] or v == "":
            params.pop(k, None)
        elif isinstance(v, (list, tuple, set)):
            params[k] = [str(x) for x in v]
        else:
            params[k] = [str(v)]
    if "offset" not in changes and any(k in changes for k in ("q", "f", "g")):
        params.pop("offset", None)
    from urllib.parse import urlencode

    qs = urlencode([(k, x) for k, vs in params.items() for x in vs])
    return request.url.path + ("?" + qs if qs else "")


def active_menu(request: Request, menus: list) -> str | None:
    """Item de menu do app que corresponde à página atual."""
    path, query = request.url.path, request.url.query
    best = None
    for _label, href in menus:
        hpath, _, hq = href.partition("?")
        if hpath == path and hq and hq in query:
            return href
        if hpath == path and best is None:
            best = href
    if best:
        return best
    prefixes = [h for _l, h in menus if path.startswith(h.partition("?")[0])]
    return max(prefixes, key=len) if prefixes else (menus[0][1] if menus else None)


templates.env.globals.update(url_with=url_with, active_menu=active_menu)


def initials(nome: str) -> str:
    parts = [p for p in (nome or "?").split("(")[0].split() if p] or ["?"]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


templates.env.filters["initials"] = initials


# ---------------------------------------------------------------------------
# Busca (search view): filtros, agrupamento, paginação
# ---------------------------------------------------------------------------
PAGE_SIZE = 80

# Filtros do mesmo grupo se somam com OU; grupos diferentes, com E (como no Odoo).
CADASTRO_FILTERS = {
    "minha": ("empresa", "Desta empresa", lambda ctx: Filter.eq("company_id", ctx["company_id"])),
    "compartilhados": ("empresa", "Compartilhados", lambda ctx: Filter.is_null("company_id")),
    "pendentes": ("nuvem", "Aguardando envio", lambda ctx: Filter.ne("sync_status", "synced")),
    "na_nuvem": ("nuvem", "Na nuvem", lambda ctx: Filter.eq("sync_status", "synced")),
}
CADASTRO_GROUPS = {"empresa": "Empresa", "nuvem": "Situação na nuvem"}


def build_filter(ctx: dict, selected: list[str], spec: dict):
    groups: dict[str, list] = {}
    for key in selected:
        if key in spec:
            g, _label, fn = spec[key]
            groups.setdefault(g, []).append(fn(ctx))
    nodes = [Filter.or_(*items) if len(items) > 1 else items[0] for items in groups.values()]
    return Filter.and_(*nodes) if nodes else Filter.TRUE


def company_label(rec, names: dict) -> str:
    if rec.shared:
        return "Todas as empresas"
    return names.get(rec.company_id, "Compartilhado com você")


def cadastro_group_key(rec, group: str, names: dict) -> str:
    if group == "empresa":
        return company_label(rec, names)
    return "Na nuvem" if rec.sync_status == "synced" else "Aguardando envio"


def run_search(ctx, env, model: str, text_filter, request: Request, q: str, f: list[str], g: str,
               offset: int) -> dict:
    dom = build_filter(ctx, f, CADASTRO_FILTERS)
    if text_filter is not None:
        dom = Filter.and_(dom, text_filter)
    Model_ = env[model]
    total = Model_.search_count(dom)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    groups = None
    if g in CADASTRO_GROUPS:
        recs = Model_.search(dom, limit=1000)
        groups = {}
        for r in recs:
            groups.setdefault(cadastro_group_key(r, g, names), []).append(r)
        groups = sorted(groups.items())
        offset = 0
    else:
        offset = max(0, min(offset, max(total - 1, 0)))
        recs = Model_.search(dom, limit=PAGE_SIZE, offset=offset)
    facets = [{"label": CADASTRO_FILTERS[k][1], "kind": "filter", "remove": url_with(request, f=[x for x in f if x != k])}
              for k in f if k in CADASTRO_FILTERS]
    if g in CADASTRO_GROUPS:
        facets.append({"label": CADASTRO_GROUPS[g], "kind": "group", "remove": url_with(request, g=None)})
    if q:
        facets.insert(0, {"label": q, "kind": "text", "remove": url_with(request, q=None)})
    return {"records": recs, "groups": groups, "total": total, "offset": offset, "limit": PAGE_SIZE,
            "names": names, "facets": facets, "q": q, "f": f, "g": g,
            "filter_options": [(k, v[0], v[1]) for k, v in CADASTRO_FILTERS.items()],
            "group_options": list(CADASTRO_GROUPS.items())}


def pick_view(request: Request, view: str | None, key: str, default: str = "list") -> str:
    """Lembra a última visão escolhida (lista/kanban) por app, na sessão."""
    views = request.session.setdefault("views", {})
    if view in ("list", "kanban"):
        views[key] = view
        request.session["views"] = views
        return view
    return views.get(key, default)


# ---------------------------------------------------------------------------
# Histórico do registro (chatter): eventos da outbox com o que mudou
# ---------------------------------------------------------------------------
TRACKED = {
    "core.produto": [("nome", "Nome"), ("sku", "SKU"), ("preco_base", "Preço"), ("uom", "Unidade"),
                     ("ncm", "NCM"), ("gtin", "Código de barras"), ("company_id", "Empresa")],
    "core.parceiro": [("nome", "Nome"), ("cpf_cnpj", "CPF/CNPJ"), ("telefone", "Telefone"),
                      ("email", "E-mail"), ("company_id", "Empresa")],
}


def record_log(env, model: str, rid: uuid.UUID, names: dict) -> list[dict]:
    events = env["sync.outbox"].search(Filter.eq("aggregate_id", rid), order="seq", limit=200)
    out, prev = [], None
    for e in events:
        pl = e.payload or {}
        changes = []
        if prev is not None:
            for fld, label in TRACKED.get(model, []):
                old, new = prev.get(fld), pl.get(fld)
                if str(old or "") != str(new or ""):
                    if fld == "preco_base":
                        old, new = brl(old or 0), brl(new or 0)
                    elif fld == "company_id":
                        old = "Todas as empresas" if not old else names.get(uuid.UUID(old), "Outra empresa")
                        new = "Todas as empresas" if not new else names.get(uuid.UUID(new), "Outra empresa")
                    changes.append({"label": label, "old": old or "—", "new": new or "—"})
        out.append({"title": EVENT_LABELS.get(e.event_type, e.event_type), "when": e.created_at,
                    "status": e.status, "version": e.aggregate_version, "changes": changes,
                    "action": e.event_type.rsplit(".", 1)[-1]})
        prev = pl
    out.reverse()
    return out


def neighbours(env, model: str, rid: uuid.UUID) -> dict:
    ids = env[model].search(limit=1000).ids
    if rid not in ids:
        return {"index": 0, "total": len(ids), "prev": None, "next": None}
    i = ids.index(rid)
    return {"index": i + 1, "total": len(ids), "prev": ids[i - 1] if i > 0 else ids[-1],
            "next": ids[i + 1] if i + 1 < len(ids) else ids[0]}


# ---------------------------------------------------------------------------
# Início (grade de apps)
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
# Produtos (app Catálogo)
# ---------------------------------------------------------------------------
@app.get("/produtos", response_class=HTMLResponse)
def produtos(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
             view: str | None = None, offset: int = 0):
    ctx = load_context(request)
    q = q.strip()
    with env_of(ctx) as env:
        text = Filter.or_(Filter.ilike("nome", q), Filter.ilike("sku", q)) if q else None
        res = run_search(ctx, env, "core.produto", text, request, q, f, g, offset)
    return render(request, "produtos.html", ctx, view=pick_view(request, view, "produtos"), **res)


def _produto_form_ctx(env, ctx, rec, form=None, **kw):
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    data = {"record": rec, "names": names, "form": form or {}, **kw}
    if rec:
        data["log"] = record_log(env, "core.produto", rec.id, names)
        data["nav"] = neighbours(env, "core.produto", rec.id)
        data["company_label"] = company_label(rec, names)
    return data


def _tab_for_error(msg: str | None) -> str:
    return "fiscal" if msg and ("NCM" in msg or "código de barras" in msg.lower()) else "geral"


@app.get("/produtos/novo", response_class=HTMLResponse)
def produto_novo(request: Request):
    ctx = load_context(request)
    form = {"uom": company_setting(ctx, "catalogo.unidade_padrao") or "un"}
    if company_setting(ctx, "catalogo.compartilhar_padrao"):
        form["compartilhar"] = "1"
    return render(request, "produto_form.html", ctx, record=None, form=form, log=[], tab="geral")


def _produto_vals(nome, sku, preco, ncm, gtin, uom, env=None) -> dict:
    if not nome.strip() or not sku.strip():
        raise ValueError("Preencha o nome e o SKU do produto.")
    if env is not None and not only_digits(ncm):
        from ..addons.mooduo_settings.models import get_value

        if get_value(env, "catalogo.exigir_ncm"):
            raise ValueError("Preencha o NCM (aba Fiscal): esta empresa exige NCM nos produtos.")
    return {"nome": nome.strip(), "sku": sku.strip().upper(), "preco_base": parse_price(preco),
            "ncm": only_digits(ncm), "gtin": only_digits(gtin), "uom": (uom or "un").strip()}


@app.post("/produtos")
def produto_criar(request: Request, nome: str = Form(""), sku: str = Form(""), preco: str = Form(""),
                  ncm: str = Form(""), compartilhar: str | None = Form(None), gtin: str = Form(""),
                  uom: str = Form("un")):
    ctx = load_context(request)
    form = dict(nome=nome, sku=sku, preco=preco, ncm=ncm, compartilhar=compartilhar, gtin=gtin, uom=uom)
    try:
        with env_of(ctx) as env:
            vals = _produto_vals(nome, sku, preco, ncm, gtin, uom, env)
            p = env["core.produto"].create({**vals, "shared": bool(compartilhar)})
            label, pid = p.display_name, p.id
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        return render(request, "produto_form.html", ctx, record=None, form=form, log=[], error=msg,
                      tab=_tab_for_error(msg))
    toast(request, "success", f"Produto {label} salvo.")
    return RedirectResponse(f"/produtos/{pid}", status_code=303)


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


def _bulk_archive(request: Request, model: str, ids: list[str], back: str, um: str, varios: str):
    ctx = load_context(request)
    try:
        if not ids:
            raise ValueError("Selecione pelo menos um registro na lista.")
        with env_of(ctx) as env:
            recs = env[model].browse(ids)
            if len(recs) != len(set(ids)):
                raise AccessError("registro inacessível")
            n = len(recs)
            recs.archive()
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(back, status_code=303)
    toast(request, "success", f"{plural(n, um, varios)}.")
    return RedirectResponse(back, status_code=303)


@app.post("/produtos/arquivar")
def produtos_arquivar_lote(request: Request, ids: list[str] = Form(default=[]), back: str = Form("/produtos")):
    back = back if back.startswith("/produtos") else "/produtos"
    return _bulk_archive(request, "core.produto", ids, back, "produto arquivado", "produtos arquivados")


@app.get("/produtos/{pid:uuid}", response_class=HTMLResponse)
def produto_abrir(request: Request, pid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["core.produto"].browse([pid])
        if not rec:
            toast(request, "error", "Esse produto não está disponível nesta empresa. Troque a empresa no topo.")
            return RedirectResponse("/produtos", status_code=303)
        data = _produto_form_ctx(env, ctx, rec, tab=request.query_params.get("tab", "geral"))
    return render(request, "produto_form.html", ctx, **data)


@app.post("/produtos/{pid:uuid}")
def produto_salvar(request: Request, pid: uuid.UUID, nome: str = Form(""), sku: str = Form(""),
                   preco: str = Form(""), ncm: str = Form(""), compartilhar: str | None = Form(None),
                   gtin: str = Form(""), uom: str = Form("un")):
    ctx = load_context(request)
    form = dict(nome=nome, sku=sku, preco=preco, ncm=ncm, compartilhar=compartilhar, gtin=gtin, uom=uom)
    try:
        with env_of(ctx) as env:
            rec = env["core.produto"].browse([pid])
            if not rec:
                raise AccessError("produto inacessível")
            vals = _produto_vals(nome, sku, preco, ncm, gtin, uom, env)
            if bool(compartilhar) != bool(rec.shared):
                vals["company_id"] = None if compartilhar else ctx["company_id"]
            changed = {k: v for k, v in vals.items() if (rec._records[0].get(k) or None) != (v or None)
                       and not (k == "preco_base" and Decimal(rec.preco_base or 0) == v)}
            if changed:
                rec.write(changed)
            label = rec.display_name
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        with env_of(ctx) as env:
            rec = env["core.produto"].browse([pid])
            if not rec:
                toast(request, "error", msg)
                return RedirectResponse("/produtos", status_code=303)
            data = _produto_form_ctx(env, ctx, rec, form=form, error=msg, tab=_tab_for_error(msg))
        return render(request, "produto_form.html", ctx, **data)
    toast(request, "success", f"{label} salvo." if changed else "Nada mudou: o produto já estava assim.")
    return RedirectResponse(f"/produtos/{pid}", status_code=303)


@app.post("/produtos/{pid:uuid}/arquivar")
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
# Clientes (app Contatos)
# ---------------------------------------------------------------------------
@app.get("/clientes", response_class=HTMLResponse)
def clientes(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
             view: str | None = None, offset: int = 0):
    ctx = load_context(request)
    q = q.strip()
    with env_of(ctx) as env:
        text = Filter.or_(Filter.ilike("nome", q), Filter.ilike("cpf_cnpj", only_digits(q) or q),
                          Filter.ilike("email", q)) if q else None
        res = run_search(ctx, env, "core.parceiro", text, request, q, f, g, offset)
    return render(request, "clientes.html", ctx, view=pick_view(request, view, "clientes", "kanban"), **res)


def _cliente_form_ctx(env, ctx, rec, form=None, **kw):
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    data = {"record": rec, "names": names, "form": form or {}, **kw}
    if rec:
        data["log"] = record_log(env, "core.parceiro", rec.id, names)
        data["nav"] = neighbours(env, "core.parceiro", rec.id)
        data["company_label"] = company_label(rec, names)
    return data


def _cliente_vals(nome, cpf_cnpj, telefone, email, env=None) -> dict:
    if not nome.strip():
        raise ValueError("Preencha o nome do cliente.")
    if env is not None and not only_digits(cpf_cnpj):
        from ..addons.mooduo_settings.models import get_value

        if get_value(env, "contatos.exigir_documento"):
            raise ValueError("Preencha o CPF ou CNPJ: esta empresa exige o documento dos clientes.")
    return {"nome": nome.strip(), "cpf_cnpj": only_digits(cpf_cnpj), "telefone": telefone.strip() or None,
            "email": email.strip() or None}


@app.get("/clientes/novo", response_class=HTMLResponse)
def cliente_novo(request: Request):
    ctx = load_context(request)
    form = {"compartilhar": "1"} if company_setting(ctx, "contatos.compartilhar_padrao") else {}
    return render(request, "cliente_form.html", ctx, record=None, form=form, log=[], tab="contato")


@app.post("/clientes")
def cliente_criar(request: Request, nome: str = Form(""), cpf_cnpj: str = Form(""), telefone: str = Form(""),
                  email: str = Form(""), compartilhar: str | None = Form(None)):
    ctx = load_context(request)
    form = dict(nome=nome, cpf_cnpj=cpf_cnpj, telefone=telefone, email=email, compartilhar=compartilhar)
    try:
        with env_of(ctx) as env:
            c = env["core.parceiro"].create({**_cliente_vals(nome, cpf_cnpj, telefone, email, env),
                                             "shared": bool(compartilhar)})
            label, cid = c.display_name, c.id
    except Exception as exc:  # noqa: BLE001
        return render(request, "cliente_form.html", ctx, record=None, form=form, log=[],
                      error=friendly_error(exc), tab="contato")
    toast(request, "success", f"Cliente {label} salvo.")
    return RedirectResponse(f"/clientes/{cid}", status_code=303)


@app.post("/clientes/arquivar")
def clientes_arquivar_lote(request: Request, ids: list[str] = Form(default=[]), back: str = Form("/clientes")):
    back = back if back.startswith("/clientes") else "/clientes"
    return _bulk_archive(request, "core.parceiro", ids, back, "cliente arquivado", "clientes arquivados")


@app.get("/clientes/{cid:uuid}", response_class=HTMLResponse)
def cliente_abrir(request: Request, cid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["core.parceiro"].browse([cid])
        if not rec:
            toast(request, "error", "Esse cliente não está disponível nesta empresa. Troque a empresa no topo.")
            return RedirectResponse("/clientes", status_code=303)
        data = _cliente_form_ctx(env, ctx, rec, tab=request.query_params.get("tab", "contato"))
    return render(request, "cliente_form.html", ctx, **data)


@app.post("/clientes/{cid:uuid}")
def cliente_salvar(request: Request, cid: uuid.UUID, nome: str = Form(""), cpf_cnpj: str = Form(""),
                   telefone: str = Form(""), email: str = Form(""), compartilhar: str | None = Form(None)):
    ctx = load_context(request)
    form = dict(nome=nome, cpf_cnpj=cpf_cnpj, telefone=telefone, email=email, compartilhar=compartilhar)
    try:
        with env_of(ctx) as env:
            rec = env["core.parceiro"].browse([cid])
            if not rec:
                raise AccessError("cliente inacessível")
            vals = _cliente_vals(nome, cpf_cnpj, telefone, email, env)
            if bool(compartilhar) != bool(rec.shared):
                vals["company_id"] = None if compartilhar else ctx["company_id"]
            changed = {k: v for k, v in vals.items() if (rec._records[0].get(k) or None) != (v or None)}
            if changed:
                rec.write(changed)
            label = rec.display_name
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        with env_of(ctx) as env:
            rec = env["core.parceiro"].browse([cid])
            if not rec:
                toast(request, "error", msg)
                return RedirectResponse("/clientes", status_code=303)
            data = _cliente_form_ctx(env, ctx, rec, form=form, error=msg, tab="contato")
        return render(request, "cliente_form.html", ctx, **data)
    toast(request, "success", f"{label} salvo." if changed else "Nada mudou: o cliente já estava assim.")
    return RedirectResponse(f"/clientes/{cid}", status_code=303)


@app.post("/clientes/{cid:uuid}/arquivar")
def cliente_arquivar(request: Request, cid: uuid.UUID):
    return _bulk_archive(request, "core.parceiro", [str(cid)], "/clientes", "cliente arquivado",
                         "clientes arquivados")


# ---------------------------------------------------------------------------
# Sincronização (outbox)
# ---------------------------------------------------------------------------
SYNC_GROUPS = {"empresa": "Empresa", "situacao": "Situação", "tipo": "Tipo de registro"}


@app.get("/sincronizacao", response_class=HTMLResponse)
def sincronizacao(request: Request, ver: str = "pendentes", g: str = "", q: str = ""):
    ctx = load_context(request)
    q = q.strip()
    with env_of(ctx) as env:
        dom = Filter.in_("status", ["pending", "sending"]) if ver == "pendentes" else Filter.TRUE
        events = list(env["sync.outbox"].search(dom, limit=200))
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    if q:
        ql = q.lower()
        events = [e for e in events if ql in str((e.payload or {}).get("nome", "")).lower()
                  or ql in str((e.payload or {}).get("sku", "")).lower()
                  or ql in EVENT_LABELS.get(e.event_type, e.event_type).lower()]
    groups = None
    if g in SYNC_GROUPS:
        groups = {}
        for e in events:
            if g == "empresa":
                k = names.get(e.company_id, str(e.company_id))
            elif g == "situacao":
                k = STATUS_LABELS.get(e.status, e.status)
            else:
                k = "Produtos" if e.aggregate_type == "core.produto" else "Clientes"
            groups.setdefault(k, []).append(e)
        groups = sorted(groups.items())
    facets = []
    if q:
        facets.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    if ver == "pendentes":
        facets.append({"label": "Aguardando envio", "kind": "filter", "remove": url_with(request, ver="todos")})
    if g in SYNC_GROUPS:
        facets.append({"label": SYNC_GROUPS[g], "kind": "group", "remove": url_with(request, g=None)})
    return render(request, "sincronizacao.html", ctx, events=events, groups=groups, ver=ver, names=names,
                  relay=relay_state, cloud_url=relay_config()["cloud_url"], facets=facets, q=q, g=g,
                  group_options=list(SYNC_GROUPS.items()), total=len(events))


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
# Módulos (app Apps)
# ---------------------------------------------------------------------------
@app.get("/modulos", response_class=HTMLResponse)
def modulos(request: Request, view: str | None = None, f: str = "", q: str = ""):
    ctx = load_context(request)
    with db.init_pool().connection() as conn:
        mods = module_overview(conn, settings.addons_path)
    q = q.strip()
    if f == "ativos":
        mods_v = [m for m in mods if m["state"] == "installed"]
    elif f == "em_breve":
        mods_v = [m for m in mods if m["state"] != "installed"]
    else:
        mods_v = mods
    if q:
        mods_v = [m for m in mods_v if q.lower() in (m["display_name"] + " " + m["name"] + " " + (m["summary"] or "")).lower()]
    facets = []
    if q:
        facets.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    if f in ("ativos", "em_breve"):
        facets.append({"label": "Ativos" if f == "ativos" else "Em breve", "kind": "filter",
                       "remove": url_with(request, f=None)})
    return render(request, "modulos.html", ctx, mods=mods_v, all_mods=mods, view=pick_view(request, view, "modulos", "kanban"),
                  facets=facets, f=f, q=q, module_app=MODULE_APP)


# ---------------------------------------------------------------------------
# Configurações (app Configurações — padrão res.config.settings)
# ---------------------------------------------------------------------------
SEGMENTOS = {"varejo": "Varejo", "restaurante": "Restaurante", "servicos": "Serviços"}


def _settings_page(request: Request, ctx: dict, submitted: dict | None = None, errors: dict | None = None):
    from ..addons.mooduo_settings.models import get_values, load_registry

    with db.init_pool().connection() as conn:
        installed = installed_modules(conn)
    sections = load_registry(settings.addons_path, installed)
    keys = [d.key for s in sections if s.installed for g in s.groups for d in g.settings]
    with env_of(ctx) as env:
        values = get_values(env, keys)
        comp = env.conn.execute(
            "SELECT razao_social, coalesce(nome_fantasia, razao_social), cnpj, segmento, uf FROM core_company WHERE id=%s",
            (ctx["company_id"],)).fetchone()
        users = env.conn.execute(
            """SELECT u.nome, u.login, u.is_admin, array_agg(coalesce(c.nome_fantasia, c.razao_social) ORDER BY c.razao_social)
                 FROM core_user u JOIN core_user_company uc ON uc.user_id = u.id JOIN core_company c ON c.id = uc.company_id
                WHERE u.ativo AND u.id IN (SELECT user_id FROM core_user_company WHERE company_id = ANY(%s))
                GROUP BY u.id ORDER BY u.is_admin DESC, u.nome""",
            (list(ctx["all_company_ids"]),)).fetchall()
    for s in sections:
        for g in s.groups:
            for d in g.settings:
                if not s.installed:
                    values[d.key] = d.default_value()
                if submitted and d.key in submitted:
                    values[d.key] = submitted[d.key]
    from ..addons.mooduo_core.models import format_cnpj

    company = {"razao_social": comp[0], "nome": comp[1], "cnpj": format_cnpj(comp[2]),
               "segmento": SEGMENTOS.get(comp[3], comp[3]), "uf": comp[4]}
    return render(request, "configuracoes.html", ctx, sections=sections, values=values, company=company,
                  users=[{"nome": u[0], "login": u[1], "is_admin": u[2], "empresas": u[3]} for u in users],
                  can_edit=ctx["user"]["is_admin"], errors=errors or {})


@app.get("/configuracoes", response_class=HTMLResponse)
def configuracoes(request: Request):
    ctx = load_context(request)
    return _settings_page(request, ctx)


@app.post("/configuracoes")
async def configuracoes_salvar(request: Request):
    from ..addons.mooduo_settings.models import load_registry, set_values

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores podem alterar as configurações. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    form = await request.form()
    with db.init_pool().connection() as conn:
        installed = installed_modules(conn)
    defs = {d.key: d for s in load_registry(settings.addons_path, installed) if s.installed
            for g in s.groups for d in g.settings}
    parsed, errors, raw = {}, {}, {}
    for key in form.getlist("__keys"):
        d = defs.get(key)
        if d is None:
            continue
        val = form.get(key)
        raw[key] = d.parse(val) if d.type == "bool" else val
        try:
            parsed[key] = d.parse(val)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        return _settings_page(request, ctx, submitted=raw, errors=errors)
    try:
        with env_of(ctx) as env:
            changed = set_values(env, parsed)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse("/configuracoes", status_code=303)
    if changed:
        toast(request, "success", f"Configurações salvas ({plural(len(changed), 'alteração', 'alterações')}).")
    else:
        toast(request, "success", "Nada mudou: as configurações já estavam assim.")
    return RedirectResponse("/configuracoes", status_code=303)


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
