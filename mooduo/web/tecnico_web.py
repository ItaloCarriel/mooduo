"""Configurações › Técnico: Modelos, Campos, Regras de registro e Direitos de acesso.

Espelha Configurações › Técnico › Modelos do Odoo: lista de todos os modelos,
formulário do modelo com abas (Campos, Direitos de acesso, Regras de registro,
Visualizações) e a janela "Abrir: Campos" para cada campo. As mudanças passam
pelo backend do Studio (com auditoria). Só administradores.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import views as V
from ..orm import registry
from .app import db, env_of, friendly_error, load_context, render, toast

router = APIRouter()
BASE = "/configuracoes/tecnico"
PAGE = 80
TABS = [("campos", "Campos"), ("direitos", "Direitos de acesso"), ("regras", "Regras de registro"),
        ("visoes", "Visualizações")]


def _T():
    from ..addons.mooduo_studio import tecnico as T

    return T


def _S():
    from ..addons.mooduo_studio import models as S

    return S


class _NotAdmin(Exception):
    pass


def _ctx(request: Request) -> dict:
    ctx = load_context(request)
    if not ctx["user"].get("is_developer"):
        toast(request, "error", "Só desenvolvedores entram em Técnico. Peça a um administrador para marcar o seu usuário.")
        raise _NotAdmin()
    return ctx


def _deny():
    return RedirectResponse("/configuracoes", status_code=303)


def _offset(request: Request) -> int:
    try:
        return max(0, int(request.query_params.get("offset") or 0))
    except ValueError:
        return 0


def _err(e: Exception) -> str:
    S = _S()
    if isinstance(e, (S.StudioError, ValueError)) or e.__class__.__name__ == "AccessError":
        return str(e)
    return friendly_error(e)


# --------------------------------------------------------------------------- modelos
@router.get(BASE + "/modelos", response_class=HTMLResponse)
def modelos(request: Request, q: str = ""):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    from .busca import Busca

    with db.init_pool().connection() as conn:
        todos = _T().all_models(conn)
    filtros = [("base", "Tipo", "Base", lambda m: m["kind"] != "personalizado"),
               ("personalizado", "Tipo", "Personalizado", lambda m: m["kind"] == "personalizado"),
               ("aceita", "Campos", "Aceitam campos novos", lambda m: m["accepts_fields"])]
    grupos = [("modulo", "Módulo", lambda m: m["module"]), ("tipo", "Tipo", lambda m: m["kind_label"])]
    busca = Busca(request, todos, textos=lambda m: f"{m['model']} {m['label']} {m['module']}", filtros=filtros,
                  grupos=grupos)
    off = _offset(request)
    items = busca.rows if busca.groups else busca.rows[off:off + PAGE]
    return render(request, "tecnico_modelos.html", ctx, items=items, grupos=busca.groups, busca=busca,
                  total=busca.total, offset=off, limit=PAGE, q=busca.q)


@router.get(BASE + "/modelos/novo")
def modelo_novo():
    return RedirectResponse("/studio/modelos/novo", status_code=303)


def _model_page(request, ctx, model: str, *, tab: str = "campos", error: str | None = None, campo: str = ""):
    T = _T()
    with db.init_pool().connection() as conn:
        info = T.get_model(conn, model)
        flds = T.fields(conn, model)
        rules = T.record_rules(conn, model)
        views = T.views_of(conn, model)
        mods = []
        if info["accepts_fields"]:
            from .studio_web import _modules_for

            mods = [("", "Personalizações (padrão)")] + [m for m in _modules_for(conn, model)
                                                          if m[0] != _S().DEFAULT_MODULE]
        menu_on = True
        if info["kind"] == T.CUSTOM:
            row = conn.execute("SELECT m.application FROM studio_model sm JOIN studio_module m ON m.name = sm.module"
                               " WHERE sm.model=%s", (model,)).fetchone()
            menu_on = bool(row and row[0])
    S = _S()
    rel_opts = sorted((m, registry.get(m)._description or m) for m in registry.keys()
                      if m in S.LINKABLE_BASE or m.startswith("x_"))
    tab = tab if tab in dict(TABS) else "campos"
    return render(request, "tecnico_modelo.html", ctx, info=info, flds=flds, ordem_opcoes=T.order_options(registry.get(model)),
                  ordem_atual=T.order_parts(info["order"]), rights=T.access_rights(model), rules=rules,
                  views=views, mods=mods, TABS=TABS, tab=tab, error=error, campo=campo, menu_on=menu_on,
                  FIELD_TYPES=S.FIELD_TYPES, rel_opts=rel_opts, VIEW_TYPES=V.VIEW_TYPES, KIND=T.KIND_LABEL,
                  BASE=BASE)


@router.get(BASE + "/modelos/{model}", response_class=HTMLResponse)
def modelo(request: Request, model: str, aba: str = "campos", campo: str = ""):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    if model not in registry:
        toast(request, "error", "Modelo não encontrado (o módulo dele está instalado?).")
        return RedirectResponse(BASE + "/modelos", status_code=303)
    return _model_page(request, ctx, model, tab=aba, campo=campo)


@router.post(BASE + "/modelos/{model}/ordem")
async def modelo_ordem(request: Request, model: str):
    """Ordenação padrão das listas do modelo (campo e direção; até duas chaves)."""
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    if model not in registry:
        toast(request, "error", "Modelo não encontrado.")
        return RedirectResponse(BASE + "/modelos", status_code=303)
    form = await request.form()
    cls = registry.get(model)
    if form.get("restaurar"):
        partes = None
    elif form.get("atalho") == "recentes":              # mais recentes primeiro
        partes = [("local_created_at" if "local_created_at" in cls._fields else "id", "desc")]
    else:
        partes = [(form.get("campo1") or "", form.get("dir1") or "asc"), (form.get("campo2") or "", form.get("dir2") or "asc")]
    try:
        with env_of(ctx) as env:
            ordem = _T().set_model_order(env, model, partes)
    except Exception as e:  # noqa: BLE001
        toast(request, "error", _err(e))
        return RedirectResponse(f"{BASE}/modelos/{model}", status_code=303)
    toast(request, "success", f"Ordenação das listas: {ordem}." if partes else f"Ordenação padrão do código restaurada ({ordem}).")
    return RedirectResponse(f"{BASE}/modelos/{model}", status_code=303)


def _grid_rows(form) -> list[dict]:
    rows: dict[str, dict] = {}
    for k, v in form.multi_items():
        if not k.startswith("l."):
            continue
        _, idx, attr = k.split(".", 2)
        rows.setdefault(idx, {})[attr] = v
    out = []
    for idx in sorted(rows, key=lambda x: int(x) if x.isdigit() else 0):
        r = rows[idx]
        out.append({"name": r.get("name", ""), "label": r.get("label", ""), "ttype": r.get("ttype", ""),
                    "relation": r.get("relation", ""), "new": r.get("new") == "1", "delete": r.get("__del") == "1",
                    "required": r.get("required") == "1", "readonly": r.get("readonly") == "1",
                    "indexed": r.get("indexed") == "1", "flags": r.get("flags") == "1"})
    return out


@router.post(BASE + "/modelos/{model}/campos", response_class=HTMLResponse)
async def modelo_campos(request: Request, model: str):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    if model not in registry:
        return RedirectResponse(BASE + "/modelos", status_code=303)
    form = await request.form()
    rows = _grid_rows(form)
    try:
        with env_of(ctx) as env:
            res = _T().save_grid(env, model, rows, module=form.get("module") or None)
    except Exception as e:  # noqa: BLE001
        return _model_page(request, ctx, model, tab="campos", error=_err(e))
    parts = [f"{n} {w}" for n, w in ((res["criados"], "criado(s)"), (res["alterados"], "alterado(s)"),
                                     (res["removidos"], "removido(s)")) if n]
    toast(request, "success", ("Campos salvos: " + ", ".join(parts) + ".") if parts else "Nada mudou.")
    return RedirectResponse(f"{BASE}/modelos/{model}?aba=campos", status_code=303)


@router.post(BASE + "/modelos/{model}/menu")
def modelo_menu(request: Request, model: str):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            href = _T().create_menu(env, model)
    except Exception as e:  # noqa: BLE001
        toast(request, "error", _err(e))
        return RedirectResponse(f"{BASE}/modelos/{model}", status_code=303)
    toast(request, "success", "Menu criado: o modelo aparece na grade de apps.")
    return RedirectResponse(href, status_code=303)


# --------------------------------------------------------------------------- campo (Abrir: Campos)
def _field_page(request, ctx, model: str, name: str, *, error: str | None = None, values: dict | None = None):
    T = _T()
    with db.init_pool().connection() as conn:
        info = T.get_model(conn, model)
        f = T.get_field(conn, model, name)
    if f is None:
        return None
    if values:
        f = {**f, **values}
    fragment = request.query_params.get("modal") == "1"
    S = _S()
    return render(request, "tecnico_campo.html", ctx, info=info, f=f, fragment=fragment, error=error,
                  COMPUTE_HELP=T.COMPUTE_HELP, FIELD_TYPES=S.FIELD_TYPES, rights=T.access_rights(model), BASE=BASE)


@router.get(BASE + "/modelos/{model}/campos/{name}", response_class=HTMLResponse)
def campo(request: Request, model: str, name: str):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    page = _field_page(request, ctx, model, name) if model in registry else None
    if page is None:
        toast(request, "error", "Campo não encontrado.")
        return RedirectResponse(f"{BASE}/modelos/{model}" if model in registry else BASE + "/modelos", status_code=303)
    return page


@router.post(BASE + "/modelos/{model}/campos/{name}", response_class=HTMLResponse)
async def campo_salvar(request: Request, model: str, name: str):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    T = _T()
    with db.init_pool().connection() as conn:
        f = T.get_field(conn, model, name) if model in registry else None
    if f is None:
        toast(request, "error", "Campo não encontrado.")
        return RedirectResponse(BASE + "/modelos", status_code=303)
    form = await request.form()
    data = {"label": form.get("label") or "", "help": form.get("help") or ""}
    try:
        with env_of(ctx) as env:
            if f["custom"]:
                data.update(required=form.get("required") == "1", readonly=form.get("readonly") == "1",
                            indexed=form.get("indexed") == "1")
                if f["computed"]:
                    data.update(compute=form.get("compute") or "", depends=form.get("depends") or "")
                T.update_field(env, f["id"], **data)
            else:
                modo = form.get("opcoes_modo") or "codigo"
                if modo == "selecao" and not (form.get("opcoes") or "").strip():
                    raise ValueError("Liste as opções, uma por linha (ex.: un;Unidade).")
                T.set_field_override(
                    env, model, name, label=data["label"], help=data["help"],
                    required=form.get("required") == "1" if form.get("__flags") else None,
                    readonly=form.get("readonly") == "1" if form.get("__flags") and not (f["computed"] or f["related"]) else None,
                    selection=(form.get("opcoes") or "") if modo == "selecao" else ("" if f["convertible"] or f["ttype"] == "selection" else None))
    except Exception as e:  # noqa: BLE001
        vals = {"label": data["label"], "help": data["help"]}
        if f["custom"] and f["computed"]:
            vals.update(compute=form.get("compute") or "", depends=[form.get("depends") or ""])
        return _field_page(request, ctx, model, name, error=_err(e), values=vals)
    toast(request, "success", f"Campo {data['label'] or name} salvo.")
    return RedirectResponse(f"{BASE}/modelos/{model}?aba=campos", status_code=303)


# --------------------------------------------------------------------------- listas globais
@router.get(BASE + "/campos", response_class=HTMLResponse)
def campos(request: Request, q: str = ""):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    from .busca import Busca

    with db.init_pool().connection() as conn:
        todos = _T().all_fields(conn)
    filtros = [("base", "Tipo", "Base", lambda f: not f["custom"]),
               ("personalizado", "Tipo", "Personalizado", lambda f: f["custom"]),
               ("obrigatorio", "Atributos", "Obrigatórios", lambda f: f["required"]),
               ("armazenado", "Atributos", "Armazenados", lambda f: f["store"]),
               ("calculado", "Atributos", "Não armazenados", lambda f: not f["store"])]
    grupos = [("modelo", "Modelo", lambda f: f["model"]), ("tipo_campo", "Tipo de campo", lambda f: f["type_label"]),
              ("tipo", "Tipo", lambda f: "Personalizado" if f["custom"] else "Base")]
    busca = Busca(request, todos, textos=lambda f: f"{f['name']} {f['label']} {f['model']}", filtros=filtros, grupos=grupos)
    off = _offset(request)
    items = busca.rows if busca.groups else busca.rows[off:off + PAGE]
    return render(request, "tecnico_campos.html", ctx, items=items, grupos=busca.groups, busca=busca,
                  total=busca.total, offset=off, limit=PAGE, q=busca.q, BASE=BASE)


@router.get(BASE + "/regras", response_class=HTMLResponse)
def regras(request: Request, q: str = ""):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        items = _T().all_rules(conn)
    ql = q.strip().lower()
    if ql:
        items = [r for r in items if ql in r["model"].lower() or ql in r["name"].lower() or ql in r["model_label"].lower()]
    off = _offset(request)
    return render(request, "tecnico_regras.html", ctx, items=items[off:off + PAGE], total=len(items), offset=off,
                  limit=PAGE, q=q, BASE=BASE)


@router.get(BASE + "/direitos", response_class=HTMLResponse)
def direitos(request: Request, q: str = ""):
    try:
        ctx = _ctx(request)
    except _NotAdmin:
        return _deny()
    items = _T().all_rights()
    ql = q.strip().lower()
    if ql:
        items = [r for r in items if ql in r["model"].lower() or ql in r["model_label"].lower()
                 or ql in r["group_label"].lower()]
    off = _offset(request)
    return render(request, "tecnico_direitos.html", ctx, items=items[off:off + PAGE], total=len(items), offset=off,
                  limit=PAGE, q=q, BASE=BASE)
