"""Telas genéricas de cadastro (lista/kanban/formulário) desenhadas pelas visões.

Produtos, Clientes e os modelos criados no Studio usam o mesmo caminho:
``views.resolve`` (base + herança) → ``renderer`` → templates ``record_*.html``.
Cada modelo pode ter uma limpeza própria (``CLEAN``) com as regras do negócio.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from markupsafe import Markup

from .. import views as V
from ..orm import AccessError, Filter, fields as F, registry
from .app import (PAGE_SIZE, company_label, company_setting, env_of, friendly_error, load_context, neighbours,
                  only_digits, pick_view, plural, record_log, render, templates, toast, url_with)
from .renderer import FormHelper, ListHelper, SearchSpec, nested_fields

router = APIRouter()


# --------------------------------------------------------------------------- regras por modelo
def _clean_produto(env, vals: dict, rec=None) -> dict:
    nome = (vals.get("nome") if "nome" in vals else (rec.nome if rec else "")) or ""
    sku = (vals.get("sku") if "sku" in vals else (rec.sku if rec else "")) or ""
    if not nome.strip() or not sku.strip():
        raise ValueError("Preencha o nome e o código do produto.")
    if "sku" in vals:
        vals["sku"] = sku.strip().upper()
    for k in ("gtin", "cfop_saida", "cfop_entrada", "natureza_receita", "imposto_seletivo_cst",
              "imposto_seletivo_classe_tributaria", "codigo_barras_abatimento"):
        if k in vals:
            vals[k] = only_digits(vals[k])
    if "uom" in vals:
        vals["uom"] = (vals["uom"] or "un").strip()
    if "preco_base" in vals and vals["preco_base"] is None:
        vals["preco_base"] = Decimal("0.00")
    field = "ncm_id" if "ncm_id" in registry.get("core.produto")._fields else "ncm"
    ncm = vals[field] if field in vals else (getattr(rec, field) if rec else None)
    if not ncm:
        from ..addons.mooduo_settings.models import get_value

        if get_value(env, "catalogo.exigir_ncm"):
            raise ValueError("Preencha o NCM (aba Cadastro): esta empresa exige NCM nos produtos.")
    return vals


def _clean_codigo(n: int, label: str):
    def clean(env, vals: dict, rec=None) -> dict:
        if "codigo" in vals:
            vals["codigo"] = only_digits(vals["codigo"])
            if not vals["codigo"] or len(vals["codigo"]) != n:
                raise ValueError(f"{label} precisa ter {n} números, sem pontos.")
        return vals
    return clean


def _clean_parceiro(env, vals: dict, rec=None) -> dict:
    nome = (vals.get("nome") if "nome" in vals else (rec.nome if rec else "")) or ""
    if not nome.strip():
        raise ValueError("Preencha o nome do cliente.")
    if "cpf_cnpj" in vals:
        vals["cpf_cnpj"] = only_digits(vals["cpf_cnpj"])
    doc = vals["cpf_cnpj"] if "cpf_cnpj" in vals else (rec.cpf_cnpj if rec else None)
    if not doc:
        from ..addons.mooduo_settings.models import get_value

        if get_value(env, "contatos.exigir_documento"):
            raise ValueError("Preencha o CPF ou CNPJ: esta empresa exige o documento dos clientes.")
    for k in ("telefone", "email"):
        if k in vals:
            vals[k] = (vals[k] or "").strip() or None
    return vals


CONFIG = {
    "core.produto": {
        "base": "/produtos", "title": "Produtos", "one": "produto", "plural": "produtos", "app": "catalogo",
        "new_title": "Novo produto", "new_label": "Cadastrar produto",
        "empty_title": "Nenhum produto ainda nesta empresa.", "empty_text": "Cadastre o primeiro produto para começar a vender.",
        "archive_one": "some das listas e do caixa, mas o histórico continua salvo.",
        "archive_many": "Os produtos selecionados somem das listas e do caixa, mas o histórico continua salvo.",
        "default_view": "list", "view_key": "produtos", "clean": _clean_produto,
        "share_setting": "catalogo.compartilhar_padrao",
    },
    "core.parceiro": {
        "base": "/clientes", "title": "Clientes", "one": "cliente", "plural": "clientes", "app": "contatos",
        "new_title": "Novo cliente", "new_label": "Cadastrar cliente",
        "empty_title": "Nenhum cliente ainda nesta empresa.", "empty_text": "Cadastre o primeiro cliente.",
        "archive_one": "some das listas, mas o histórico continua salvo.",
        "archive_many": "Os clientes selecionados somem das listas, mas o histórico continua salvo.",
        "default_view": "kanban", "view_key": "clientes", "clean": _clean_parceiro,
        "share_setting": "contatos.compartilhar_padrao",
    },
}


def _aux(base, title, one, plural, new_label, clean=None, empty_text="", female=False):
    art = "a" if female else "o"
    return {"base": base, "title": title, "one": one, "plural": plural, "app": "catalogo",
            "new_title": f"Nov{art} {one}", "new_label": new_label,
            "empty_title": f"Nenhum{'a' if female else ''} {one} cadastrad{art} ainda.",
            "empty_text": empty_text or f"Cadastre {'a' if female else 'o'} primeir{art} {one}.",
            "archive_one": "some das buscas do cadastro de produto; os produtos que já usam continuam iguais.",
            "archive_many": "Os registros selecionados somem das buscas; os produtos que já usam continuam iguais.",
            "default_view": "list", "view_key": base.strip("/").replace("/", "_"), "clean": clean, "share_setting": None}


CONFIG.update({
    "fiscal.ncm": _aux("/catalogo/ncm", "NCM", "NCM", "NCMs", "Cadastrar NCM", _clean_codigo(8, "O NCM"),
                       "Os produtos só escolhem NCMs cadastrados aqui."),
    "fiscal.cest": _aux("/catalogo/cest", "CEST", "CEST", "CESTs", "Cadastrar CEST", _clean_codigo(7, "O CEST")),
    "fiscal.grupo_tributacao": _aux("/catalogo/grupos-tributacao", "Grupos de tributação", "grupo de tributação",
                                    "grupos de tributação", "Cadastrar grupo",
                                    empty_text="O grupo leva a tributação da reforma (IBS/CBS) para os produtos."),
    "catalogo.fabricante": _aux("/catalogo/fabricantes", "Fabricantes", "fabricante", "fabricantes",
                                "Cadastrar fabricante"),
    "catalogo.marca": _aux("/catalogo/marcas", "Marcas", "marca", "marcas", "Cadastrar marca", female=True),
    "catalogo.linha": _aux("/catalogo/linhas", "Linhas", "linha", "linhas", "Cadastrar linha", female=True),
    "catalogo.sublinha": _aux("/catalogo/sublinhas", "Sublinhas", "sublinha", "sublinhas", "Cadastrar sublinha",
                              female=True),
})


def config_for(model: str) -> dict:
    if model in CONFIG:
        return CONFIG[model]
    cls = registry.get(model)
    label = cls._description or model
    return {"base": f"/x/{model}", "title": label, "one": "registro", "plural": "registros", "app": None,
            "new_title": f"Novo: {label}", "new_label": "Cadastrar", "empty_title": f"Nada em {label} ainda.",
            "empty_text": "Cadastre o primeiro registro.", "archive_one": "some das listas, mas o histórico continua salvo.",
            "archive_many": "Os registros selecionados somem das listas, mas o histórico continua salvo.",
            "default_view": "list", "view_key": model, "clean": None, "share_setting": None}


def _custom_model_or_404(model: str):
    if not model.startswith("x_") or model not in registry:
        raise LookupError("Este cadastro não existe ou o módulo dele não está instalado.")
    return model


def _bound(env, model: str) -> list[dict]:
    try:
        from ..addons.mooduo_studio.actions import bound_actions

        return bound_actions(env.conn, model)
    except Exception:  # noqa: BLE001
        return []


def _app_icon(cfg: dict, model: str) -> Markup:
    ui = templates.env.get_template("_ui.html").module
    if cfg.get("custom_icon"):
        return ui.custom_icon(*cfg["custom_icon"], 64)
    return ui.app_icon(cfg["app"] or "apps", 64)


# --------------------------------------------------------------------------- lista
def list_page(request: Request, model: str, q: str, f: list[str], g: str, view: str | None, offset: int):
    ctx = load_context(request)
    cfg = config_for(model)
    q = q.strip()
    with env_of(ctx) as env:
        cls = registry.get(model)
        search_root, _p, _e = V.resolve(env.conn, model, "search")
        spec = SearchSpec(search_root, cls)
        dom = spec.filter_domain(env, f)
        text = spec.text_domain(q)
        if text is not None:
            dom = Filter.and_(dom, text)
        M = env[model]
        total = M.search_count(dom)
        names = {c["id"]: c["nome"] for c in ctx["companies"]}
        L = ListHelper(env, cls, names=names, active_company=ctx["active_company"])
        L.base = cfg["base"]
        groups = None
        if g in spec.groups:
            recs = M.search(dom, limit=1000)
            groups = {}
            for r in recs:
                row = r._records[0]
                if g == "empresa":
                    key = company_label(r, names) if "shared" in cls._fields else names.get(row.get("company_id"), "—")
                elif g == "nuvem":
                    key = "Na nuvem" if row.get("sync_status") == "synced" else "Aguardando envio"
                else:
                    key = L.display(row, g) or "Sem valor"
                groups.setdefault(key, []).append(r)
            groups = sorted(groups.items())
            offset = 0
        else:
            offset = max(0, min(offset, max(total - 1, 0)))
            recs = M.search(dom, limit=PAGE_SIZE, offset=offset)
        list_root, _p, _e = V.resolve(env.conn, model, "list")
        kanban_root, _p, _e = V.resolve(env.conn, model, "kanban")
        bound = _bound(env, model)
        facets = [{"label": spec.filters[k][1], "kind": "filter", "remove": url_with(request, f=[x for x in f if x != k])}
                  for k in f if k in spec.filters]
        if g in spec.groups:
            facets.append({"label": spec.groups[g], "kind": "group", "remove": url_with(request, g=None)})
        if q:
            facets.insert(0, {"label": q, "kind": "text", "remove": url_with(request, q=None)})
        return render(request, "record_list.html", ctx, cfg=cfg, records=recs, groups=groups, total=total, offset=offset,
                      limit=PAGE_SIZE, names=names, facets=facets, q=q, f=f, g=g, L=L, list_arch=list_root,
                      kanban_arch=kanban_root, bound_actions=bound, search_placeholder=spec.placeholder,
                      filter_options=[(k, v[0], v[1]) for k, v in spec.filters.items()],
                      group_options=list(spec.groups.items()), app_icon_html=_app_icon(cfg, model),
                      view=pick_view(request, view, cfg["view_key"], cfg["default_view"]))


# --------------------------------------------------------------------------- formulário
def _tab_for_error(msg: str | None, root=None, cls=None) -> str | None:
    """Aba que tem o campo citado na mensagem de erro (para abrir direto nela)."""
    if not msg:
        return None
    if root is not None and cls is not None:
        low = msg.lower()
        best, size = None, 0  # o rótulo mais longo citado na mensagem decide a aba
        for page in root.iter("page"):
            for fe in page.iter("field"):
                fld = cls._fields.get(fe.get("name") or "")
                for lb in (fe.get("string"), fld.string if fld is not None else None):
                    if lb and len(lb) > 2 and lb.lower() in low and len(lb) > size:
                        best, size = page.get("name"), len(lb)
        if best:
            return best
    return "fiscal" if ("NCM" in msg or "código de barras" in msg.lower()) else None


def _form_ctx(env, ctx, model: str, rec, *, submitted=None, error=None, tab=None, defaults=None) -> dict:
    cfg = config_for(model)
    cls = registry.get(model)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    root, _p, _e = V.resolve(env.conn, model, "form")
    row = dict(rec._records[0]) if rec else dict(defaults or {})
    R = FormHelper(env, cls, root, row=row, submitted=submitted, names=names, active_company=ctx["active_company"],
                   tab=tab or _tab_for_error(error, root, cls), error=error)
    # pré-carrega opções e rótulos (a transação fecha antes de desenhar)
    nested = nested_fields(root)
    for el in root.iter("field"):
        if el in nested:
            continue
        fld = cls._fields.get(el.get("name"))
        if R.is_grid(el):
            G = R.grid(el)
            G.rows()
            for c in G.columns:
                if G.meta(c).ttype == "many2one":
                    G.options(c)
            continue
        if isinstance(fld, (F.Many2one, F.Many2many)) and not R.readonly(el):
            R.options(el.get("name"))
        if fld is not None:
            R.display(row, el.get("name"), el.get("widget"))
            if isinstance(fld, (F.One2many, F.Many2many)):
                for rid in row.get(el.get("name")) or []:
                    R.ref_label(fld.comodel, rid)
    header = []
    hdr = root.find("./header")
    if hdr is not None:
        acts = {str(a["id"]): a for a in _bound(env, model)}
        for b in hdr.iter("button"):
            if b.get("type", "action") == "action" and b.get("name") in acts:
                header.append({"id": b.get("name"), "string": b.get("string") or acts[b.get("name")]["name"],
                               "primary": "btn-primary" in (b.get("class") or "")})
    data = {"cfg": cfg, "R": R, "form_arch": root, "record": rec, "error": error, "header_buttons": header,
            "bound_actions": _bound(env, model), "has_sync": "sync_status" in cls._fields, "log": []}
    if rec:
        data["log"] = record_log(env, model, rec.id, names)
        data["nav"] = neighbours(env, model, rec.id)
    return data


def _defaults(ctx, env, model: str) -> dict:
    cls = registry.get(model)
    out = {}
    for name, fld in cls._fields.items():
        if fld.default is not None and fld.column and not callable(fld.default):
            out[name] = fld.default
    if model == "core.produto":
        out["uom"] = company_setting(ctx, "catalogo.unidade_padrao") or "un"
    cfg = config_for(model)
    if cfg.get("share_setting") and company_setting(ctx, cfg["share_setting"]):
        out["shared"] = True
    for f in cls._f_company_dep:
        out[f.name] = f.get_default(env)
    return out


def form_new(request: Request, model: str):
    ctx = load_context(request)
    with env_of(ctx) as env:
        data = _form_ctx(env, ctx, model, None, defaults=_defaults(ctx, env, model))
        return render(request, "record_form.html", ctx, **data)


def form_open(request: Request, model: str, rid: uuid.UUID):
    ctx = load_context(request)
    cfg = config_for(model)
    with env_of(ctx) as env:
        rec = env[model].browse([rid])
        if not rec:
            toast(request, "error", f"Esse {cfg['one']} não está disponível nesta empresa. Troque a empresa no topo.")
            return RedirectResponse(cfg["base"], status_code=303)
        data = _form_ctx(env, ctx, model, rec, tab=request.query_params.get("tab"))
        return render(request, "record_form.html", ctx, **data)


def _submitted(form) -> dict:
    out = {}
    for k in form.keys():
        vals = form.getlist(k)
        out[k] = vals if len(vals) > 1 else (vals[0] if isinstance(vals[0], str) else "")
    return out


async def _files(form) -> dict:
    out = {}
    for k in form.keys():
        v = form.get(k)
        if hasattr(v, "read") and getattr(v, "filename", ""):
            data = await v.read()
            if len(data) > 5 * 1024 * 1024:
                raise ValueError("Arquivo grande demais (máximo 5 MB).")
            out[k] = data
    return out


async def form_create(request: Request, model: str):
    ctx = load_context(request)
    cfg = config_for(model)
    form = await request.form()
    submitted = _submitted(form)
    try:
        files = await _files(form)
        with env_of(ctx) as env:
            root, _p, _e = V.resolve(env.conn, model, "form")
            R = FormHelper(env, registry.get(model), root, row={}, submitted=None, names={}, active_company="")
            vals = R.parse(form, files)
            if cfg["clean"]:
                vals = cfg["clean"](env, vals)
            vals = {k: v for k, v in vals.items() if not (v is None and k not in ("shared",))}
            rec = env[model].create(vals)
            label, rid = rec.display_name, rec.id
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        with env_of(ctx) as env:
            data = _form_ctx(env, ctx, model, None, submitted=submitted, error=msg, defaults={})
            return render(request, "record_form.html", ctx, **data)
    toast(request, "success", f"{cfg['one'].capitalize()} {label} salvo.")
    return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)


def _tab_qs(form) -> str:
    tab = (form.get("_tab") or "").strip()
    return f"?tab={tab}" if tab and tab.replace("_", "").isalnum() else ""


def _same(old, new) -> bool:
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        try:
            return Decimal(str(old or 0)) == Decimal(str(new or 0))
        except Exception:  # noqa: BLE001
            return False
    if isinstance(old, list) or isinstance(new, list):
        return set(old or []) == set(new or [])
    return (old if old not in ("", None) else None) == (new if new not in ("", None) else None)


async def form_save(request: Request, model: str, rid: uuid.UUID):
    ctx = load_context(request)
    cfg = config_for(model)
    form = await request.form()
    submitted = _submitted(form)
    changed = {}
    try:
        files = await _files(form)
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                raise AccessError(f"{cfg['one']} inacessível")
            root, _p, _e = V.resolve(env.conn, model, "form")
            R = FormHelper(env, registry.get(model), root, row=dict(rec._records[0]), submitted=None, names={},
                           active_company="")
            vals = R.parse(form, files)
            if cfg["clean"]:
                vals = cfg["clean"](env, vals, rec)
            if "shared" in vals:
                want = vals.pop("shared")
                if bool(want) != bool(rec._records[0].get("shared")):
                    vals["company_id"] = None if want else ctx["company_id"]
            cls = registry.get(model)
            changed = {k: v for k, v in vals.items()
                       if (isinstance(cls._fields.get(k), F.One2many) and v)
                       or (not isinstance(cls._fields.get(k), F.One2many) and not _same(rec._records[0].get(k), v))}
            if changed:
                rec.write(changed)
            label = rec.display_name
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                toast(request, "error", msg)
                return RedirectResponse(cfg["base"], status_code=303)
            data = _form_ctx(env, ctx, model, rec, submitted=submitted, error=msg)
            return render(request, "record_form.html", ctx, **data)
    toast(request, "success", f"{label} salvo." if changed else f"Nada mudou: o {cfg['one']} já estava assim.")
    return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)


def bulk_archive(request: Request, model: str, ids: list[str], back: str):
    ctx = load_context(request)
    cfg = config_for(model)
    back = back if back.startswith(cfg["base"]) else cfg["base"]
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
    toast(request, "success", f"{plural(n, cfg['one'] + ' arquivado', cfg['plural'] + ' arquivados')}.")
    return RedirectResponse(back, status_code=303)


# --------------------------------------------------------------------------- rotas: Produtos e Clientes
def _routes(model: str, base: str):
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


# --------------------------------------------------------------------------- rotas: modelos do Studio (/x/<modelo>)
def _guard(request: Request, model: str):
    try:
        _custom_model_or_404(model)
    except LookupError as e:
        toast(request, "error", str(e))
        return RedirectResponse("/", status_code=303)
    return None


@router.get("/x/{model}", response_class=HTMLResponse)
def x_lista(request: Request, model: str, q: str = "", f: list[str] = Query(default=[]), g: str = "",
            view: str | None = None, offset: int = 0):
    load_context(request)
    return _guard(request, model) or list_page(request, model, q, f, g, view, offset)


@router.get("/x/{model}/novo", response_class=HTMLResponse)
def x_novo(request: Request, model: str):
    load_context(request)
    return _guard(request, model) or form_new(request, model)


@router.post("/x/{model}")
async def x_criar(request: Request, model: str):
    load_context(request)
    return _guard(request, model) or await form_create(request, model)


@router.post("/x/{model}/arquivar")
async def x_arquivar_lote(request: Request, model: str):
    load_context(request)
    if (r := _guard(request, model)) is not None:
        return r
    form = await request.form()
    return bulk_archive(request, model, form.getlist("ids"), form.get("back") or f"/x/{model}")


@router.get("/x/{model}/{rid:uuid}", response_class=HTMLResponse)
def x_abrir(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or form_open(request, model, rid)


@router.post("/x/{model}/{rid:uuid}")
async def x_salvar(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or await form_save(request, model, rid)


@router.post("/x/{model}/{rid:uuid}/arquivar")
def x_arquivar(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or bulk_archive(request, model, [str(rid)], f"/x/{model}")


# --------------------------------------------------------------------------- executar ação do servidor
@router.post("/acoes/{aid:uuid}/executar")
async def acao_executar(request: Request, aid: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    ids = [i for i in form.getlist("ids") if i]
    back = form.get("back") or "/"
    back = back if back.startswith("/") and not back.startswith("//") else "/"
    try:
        from ..addons.mooduo_studio.actions import actions, run_action

        if not ids:
            raise ValueError("Selecione pelo menos um registro.")
        with env_of(ctx) as env:
            a = next((x for x in actions(env.conn) if x["id"] == aid and x["binding"]), None)
            if a is None:
                raise ValueError("Esta ação não existe mais ou o módulo dela foi desinstalado.")
            recs = env[a["model"]].browse(ids)
            if len(recs) != len(set(ids)):
                raise AccessError("registro inacessível")
            res = run_action(env, a, recs, manual=True)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(back, status_code=303)
    msg = f"{a['name']}: {plural(res['n'], 'registro', 'registros')}."
    if res["log"]:
        msg += " " + " · ".join(res["log"][:3])
    if res["n"] == 0:
        msg = f"{a['name']}: nenhum registro selecionado atende ao filtro da ação."
    toast(request, "success", msg)
    return RedirectResponse(back, status_code=303)


_routes("core.produto", "/produtos")
_routes("core.parceiro", "/clientes")
for _model in ("fiscal.ncm", "fiscal.cest", "fiscal.grupo_tributacao", "catalogo.fabricante", "catalogo.marca",
               "catalogo.linha", "catalogo.sublinha"):
    _routes(_model, CONFIG[_model]["base"])
