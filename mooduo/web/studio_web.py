"""Telas do Studio (dentro do app Apps): módulos, modelos, campos, visões, ações, auditoria.

Toda criação passa por um assistente de poucos passos (no máximo 5 campos por passo).
Só administradores entram; cada mudança fica na auditoria do Studio.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from .. import views as V
from ..orm import registry
from .app import db, env_of, friendly_error, load_context, plural, render, toast
from .renderer import FormHelper, ListHelper

router = APIRouter()


def _S():
    from ..addons.mooduo_studio import models as S

    return S


def _A():
    from ..addons.mooduo_studio import actions as A

    return A


class NotAdmin(Exception):
    pass


def admin_ctx(request: Request) -> dict:
    ctx = load_context(request)
    if not ctx["user"].get("is_developer"):
        toast(request, "error", "Só desenvolvedores podem usar o Studio. Peça a um administrador para marcar o seu usuário.")
        raise NotAdmin()
    return ctx


def _deny():
    return RedirectResponse("/modulos", status_code=303)


# --------------------------------------------------------------------------- assistente genérico
class Wizard:
    """Passos com até 5 campos; valores dos outros passos viajam escondidos no formulário."""

    def __init__(self, key: str, title: str, crumbs: list, action: str, steps: list[dict], finish: str):
        self.key, self.title, self.crumbs, self.action, self.steps, self.finish = key, title, crumbs, action, steps, finish
        for st in steps:
            assert len(st["fields"]) <= 5, f"{key}: passo com mais de 5 campos"

    def visible(self, fld: dict, values: dict) -> bool:
        cond = fld.get("show_if")
        if not cond:
            return True
        name, allowed = cond
        return values.get(name) in allowed

    def step_fields(self, i: int, values: dict) -> list[dict]:
        return [f for f in self.steps[i]["fields"] if self.visible(f, values)]

    def names(self) -> list[str]:
        return [f["name"] for st in self.steps for f in st["fields"] if f["type"] != "note"]

    def read(self, form, values: dict | None = None) -> dict:
        values = dict(values or {})
        for f in [f for st in self.steps for f in st["fields"]]:
            n = f["name"]
            if f["type"] == "note":
                continue
            if f["type"] == "checkboxes":
                if n in form or f"__has_{n}" in form:
                    values[n] = [x for x in form.getlist(n) if x]
            elif f["type"] == "checkbox":
                if f"__has_{n}" in form:
                    values[n] = bool(form.get(n))
            elif n in form:
                values[n] = form.get(n)
        return values

    def next_step(self, i: int, values: dict, direction: int) -> int:
        j = i + direction
        while 0 <= j < len(self.steps) and not self.step_fields(j, values):
            j += direction
        return max(0, min(j, len(self.steps) - 1))

    def missing(self, i: int, values: dict) -> str | None:
        for f in self.step_fields(i, values):
            if f.get("required") and not (values.get(f["name"]) or "").strip():
                return f"Preencha: {f['label']}."
        return None

    def is_last(self, i: int, values: dict) -> bool:
        return self.next_step(i, values, 1) == i or all(not self.step_fields(j, values) for j in range(i + 1, len(self.steps)))

    def page(self, request, ctx, i: int, values: dict, error: str | None = None, extra: dict | None = None):
        visible_steps = [j for j in range(len(self.steps)) if self.step_fields(j, values)]
        return render(request, "studio_wizard.html", ctx, W=self, step=i, values=values, error=error,
                      fields=self.step_fields(i, values), visible_steps=visible_steps,
                      last=self.is_last(i, values), extra=extra or {})


async def run_wizard(request: Request, ctx: dict, W: Wizard, defaults: dict, done):
    """GET mostra o 1º passo; POST navega (voltar/avançar) e conclui chamando ``done(values)``."""
    if request.method == "GET":
        return W.page(request, ctx, W.next_step(-1, defaults, 1), defaults)
    form = await request.form()
    i = int(form.get("__passo") or 0)
    values = W.read(form, defaults)
    go = form.get("__ir") or "avancar"
    if go == "voltar":
        return W.page(request, ctx, W.next_step(i, values, -1), values)
    err = W.missing(i, values)
    if err:
        return W.page(request, ctx, i, values, err)
    if go == "avancar" and not W.is_last(i, values):
        return W.page(request, ctx, W.next_step(i, values, 1), values)
    try:
        return done(values)
    except Exception as exc:  # noqa: BLE001
        msg = friendly_error(exc)
        target = i
        for j, st in enumerate(W.steps):  # volta para o passo do campo citado no erro
            if any(f["label"].split(" (")[0].lower() in msg.lower() for f in st["fields"] if f["type"] != "note"):
                target = j
                break
        return W.page(request, ctx, target, values, msg)


def _modules_for(conn, model: str | None = None) -> list[tuple]:
    S = _S()
    inst = S.installed_set(conn)
    out = []
    for m in S.data_modules(conn):
        if m["name"] not in inst:
            continue
        if model:
            owner = S.model_owner(conn, model)
            if owner and owner not in S._closure(conn, m["name"]):
                continue
        out.append((m["name"], m["display_name"]))
    return out


# --------------------------------------------------------------------------- módulos
@router.get("/studio/modulos/novo", response_class=HTMLResponse)
@router.post("/studio/modulos/novo", response_class=HTMLResponse)
async def modulo_novo(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        inst = S.installed_set(conn)
        from ..config import settings
        from ..modules.manifest import load_manifests

        files = load_manifests(settings.addons_path)
        dep_opts = [(n, files[n].display_name or n) for n in files if n in inst and n != "mooduo_core"]
        dep_opts += [(m["name"], m["display_name"]) for m in S.data_modules(conn)]
    W = Wizard("modulo", "Novo módulo", [("Módulos", "/modulos"), ("Novo módulo", None)], "/studio/modulos/novo", [
        {"title": "Identificação", "help": "Como o módulo aparece para as pessoas.", "fields": [
            {"name": "display_name", "label": "Nome do módulo", "type": "text", "required": True,
             "placeholder": "ex.: Frota", "help": "Aparece na tela inicial e em Apps."},
            {"name": "name", "label": "Nome técnico", "type": "text", "placeholder": "mooduo_x_frota",
             "help": "Deixe em branco para gerar a partir do nome. Começa com mooduo_x_."},
            {"name": "summary", "label": "Descrição", "type": "textarea", "help": "Uma frase sobre para que serve."},
        ]},
        {"title": "Aparência e dependências", "help": "Ícone, cor e de quais módulos este precisa.", "fields": [
            {"name": "icon", "label": "Ícone", "type": "icon", "options": [(i, i) for i in S.ICONS]},
            {"name": "color", "label": "Cor", "type": "color", "options": [(c, c) for c in S.COLORS]},
            {"name": "depends", "label": "Depende de", "type": "checkboxes", "options": dep_opts,
             "help": "O Núcleo entra sempre. Marque os módulos cujos cadastros este vai usar."},
            {"name": "install", "label": "Instalar agora", "type": "checkbox",
             "help": "Cria as tabelas e mostra o app na tela inicial."},
        ]},
    ], "Criar módulo")

    def done(v):
        with env_of(ctx) as env:
            name = S.create_module(env, name=v.get("name") or "", display_name=v.get("display_name") or "",
                                   summary=v.get("summary") or "", icon=v.get("icon") or "layers",
                                   color=v.get("color") or S.COLORS[0], depends=v.get("depends") or [],
                                   install=bool(v.get("install")))
        toast(request, "success", f"Módulo {v.get('display_name')} criado" + (" e instalado." if v.get("install") else "."))
        return RedirectResponse(f"/studio/modulos/{name}", status_code=303)

    return await run_wizard(request, ctx, W, {"icon": "layers", "color": S.COLORS[0], "install": True, "depends": []}, done)


@router.get("/studio/modulos/{name}", response_class=HTMLResponse)
def modulo_abrir(request: Request, name: str):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        mods = {m["name"]: m for m in S.data_modules(conn)}
        if name not in mods:
            toast(request, "error", "Módulo não encontrado.")
            return RedirectResponse("/modulos", status_code=303)
        m = mods[name]
        models = S._rows(conn, "SELECT * FROM studio_model WHERE module=%s ORDER BY sequence, created_at", (name,))
        flds = S._rows(conn, "SELECT * FROM studio_field WHERE module=%s ORDER BY model, sequence", (name,))
        vws = S._rows(conn, "SELECT * FROM studio_view WHERE module=%s ORDER BY model, vtype", (name,))
        acts = S._rows(conn, "SELECT * FROM studio_action WHERE module=%s ORDER BY sequence, created_at", (name,))
        regras = S._rows(conn, "SELECT id, name, model, trigger, active FROM studio_automation WHERE module=%s ORDER BY created_at", (name,))
        progs = S._rows(conn, "SELECT id, name, interval_number, interval_type, active FROM studio_cron WHERE module=%s ORDER BY created_at", (name,))
        migs = S._rows(conn, "SELECT * FROM studio_migration WHERE module=%s ORDER BY id DESC LIMIT 30", (name,))
        deps = S.dependents(conn, name)
    return render(request, "studio_module.html", ctx, m=m, models=models, flds=flds, vws=vws, acts=acts, migs=migs, regras=regras, progs=progs,
                  dependents=deps, FIELD_TYPES=S.FIELD_TYPES, KINDS=_A().KINDS,
                  TRIGGERS=__import__("mooduo.addons.mooduo_studio.automacao", fromlist=["TRIGGERS"]).TRIGGERS,
                  VIEW_TYPES=V.VIEW_TYPES, tab=request.query_params.get("tab", "modelos"))


def _module_op(request: Request, name: str, op):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            msg = op(env)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        toast(request, "success", msg)
    return RedirectResponse(f"/studio/modulos/{name}", status_code=303)


@router.post("/studio/modulos/{name}/instalar")
def modulo_instalar(request: Request, name: str):
    def op(env):
        done = _S().install_module(env, name)
        return "Módulo instalado." if len(done) <= 1 else f"Instalados: {', '.join(done)}."
    return _module_op(request, name, op)


@router.post("/studio/modulos/{name}/desinstalar")
def modulo_desinstalar(request: Request, name: str):
    def op(env):
        done = _S().uninstall_module(env, name)
        return "Módulo desinstalado." if len(done) <= 1 else f"Desinstalados: {', '.join(done)}."
    return _module_op(request, name, op)


@router.post("/studio/modulos/{name}/editar")
async def modulo_editar(request: Request, name: str):
    form = await request.form()

    def op(env):
        _S().update_module(env, name, display_name=form.get("display_name") or "", summary=form.get("summary") or "",
                           icon=form.get("icon") or "layers", color=form.get("color") or "#0B6B57")
        return "Módulo salvo."
    return _module_op(request, name, op)


@router.get("/studio/modulos/{name}/exportar")
def modulo_exportar(request: Request, name: str):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with env_of(ctx) as env:
        text = _S().export_yaml(env.conn, name)
        _S().audit(env, "módulo exportado", name)
    return PlainTextResponse(text, media_type="application/x-yaml",
                             headers={"Content-Disposition": f'attachment; filename="{name}.mooduo_module.yaml"'})


# --------------------------------------------------------------------------- modelos e campos
@router.get("/studio/modelos", response_class=HTMLResponse)
def modelos(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    if request.query_params.get("studio") != "1":  # a lista agora fica em Configurações › Técnico › Modelos
        return RedirectResponse("/configuracoes/tecnico/modelos", status_code=303)
    S = _S()
    with db.init_pool().connection() as conn:
        items = S.editable_models(conn)
        counts = dict(conn.execute("SELECT model, count(*) FROM studio_field GROUP BY model").fetchall())
    for it in items:
        it["n_custom"] = counts.get(it["model"], 0)
        it["n_fields"] = len(registry.get(it["model"])._fields) if it["model"] in registry else 0
    return render(request, "studio_models.html", ctx, items=items, SCOPES=S.SCOPES)


@router.get("/studio/modelos/novo", response_class=HTMLResponse)
@router.post("/studio/modelos/novo", response_class=HTMLResponse)
async def modelo_novo(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        mods = _modules_for(conn)
    if not mods:
        toast(request, "error", "Crie e instale um módulo antes de criar modelos.")
        return RedirectResponse("/studio/modulos/novo", status_code=303)
    W = Wizard("modelo", "Novo modelo", [("Modelos", "/configuracoes/tecnico/modelos"), ("Novo modelo", None)],
               "/studio/modelos/novo", [
        {"title": "O que vai ser cadastrado", "help": "Um modelo é um tipo de cadastro novo, como Veículo ou Contrato.",
         "fields": [
            {"name": "module", "label": "Módulo", "type": "select", "options": mods, "required": True},
            {"name": "label", "label": "Nome do modelo", "type": "text", "required": True, "placeholder": "ex.: Veículo"},
            {"name": "model", "label": "Nome técnico", "type": "text", "placeholder": "x_veiculo",
             "help": "Deixe em branco para gerar. Começa com x_."},
         ]},
        {"title": "Empresas", "help": "Quem enxerga os registros deste modelo.", "fields": [
            {"name": "scope", "label": "Os registros são", "type": "select", "options": list(S.SCOPES.items()),
             "required": True},
            {"name": "description", "label": "Descrição", "type": "textarea"},
        ]},
    ], "Criar modelo")

    def done(v):
        with env_of(ctx) as env:
            model = S.create_model(env, module=v["module"], label=v.get("label") or "", model=v.get("model") or "",
                                   scope=v.get("scope") or "empresa", description=v.get("description") or "")
        toast(request, "success", f"Modelo {v.get('label')} criado. Agora adicione os campos.")
        return RedirectResponse(f"/studio/modelos/{model}", status_code=303)

    defaults = {"scope": "empresa", "module": request.query_params.get("module") or mods[0][0]}
    return await run_wizard(request, ctx, W, defaults, done)


@router.get("/studio/modelos/{model}", response_class=HTMLResponse)
def modelo_abrir(request: Request, model: str):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    if model not in registry:
        toast(request, "error", "Modelo não encontrado (o módulo dele está instalado?).")
        return RedirectResponse("/studio/modelos", status_code=303)
    with db.init_pool().connection() as conn:
        items = {m["model"]: m for m in S.editable_models(conn)}
        flds = S.fields_of(conn, model)
        views = [v for v in V.all_views(conn) if v.model == model]
        acts = [a for a in _A().actions(conn) if a["model"] == model]
        mods = _modules_for(conn, model)
        opcoes = S.model_options(conn, model)                      # só os modelos criados no Studio
        instalados = S.installed_set(conn)
    from .records import config_for

    return render(request, "studio_model.html", ctx, model=model, info=items.get(model, {"label": model}), flds=flds,
                  views=views, acts=acts, mods=mods, base=config_for(model)["base"], VIEW_TYPES=V.VIEW_TYPES,
                  opcoes=opcoes, chatter_instalado="mooduo_mensagens" in instalados,
                  email_instalado="mooduo_email" in instalados)


@router.post("/studio/modelos/{model}/opcoes")
async def modelo_opcoes(request: Request, model: str):
    """Opções da ficha do modelo (thread, atividades, e-mail, lista de bloqueio). Só para os modelos criados no Studio."""
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    form = await request.form()
    marcadas = {k: str(form.get(k) or "") == "1" for k in S.OPCOES_MODELO}
    try:
        with env_of(ctx) as env:
            S.set_model_options(env, model, **marcadas)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        toast(request, "success", "Opções do modelo salvas.")
    return RedirectResponse(f"/studio/modelos/{model}", status_code=303)


@router.get("/studio/campos/novo", response_class=HTMLResponse)
@router.post("/studio/campos/novo", response_class=HTMLResponse)
async def campo_novo(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    model = request.query_params.get("model") or ""
    if model not in registry:
        toast(request, "error", "Escolha um modelo para adicionar o campo.")
        return RedirectResponse("/studio/modelos", status_code=303)
    with db.init_pool().connection() as conn:
        mods = _modules_for(conn, model)
        links = [(m["model"], m["label"]) for m in S.editable_models(conn) if m.get("installed", True)]
        links.append(("core.company", "Empresa"))
    if not mods:
        toast(request, "error", "Nenhum módulo instalado pode mudar este modelo. Crie um módulo primeiro.")
        return RedirectResponse(f"/studio/modelos/{model}", status_code=303)
    label = registry.get(model)._description or model
    rel_types = ("many2one", "one2many", "many2many")
    W = Wizard("campo", f"Novo campo em {label}", [("Modelos", "/configuracoes/tecnico/modelos"), (label, f"/studio/modelos/{model}"),
                                                   ("Novo campo", None)], f"/studio/campos/novo?model={model}", [
        {"title": "O básico", "help": "O que o campo guarda.", "fields": [
            {"name": "module", "label": "Módulo", "type": "select", "options": mods, "required": True,
             "help": "O campo some se este módulo for desinstalado."},
            {"name": "label", "label": "Rótulo", "type": "text", "required": True, "placeholder": "ex.: Cor"},
            {"name": "name", "label": "Nome técnico", "type": "text", "placeholder": "x_cor",
             "help": "Deixe em branco para gerar. Começa com x_."},
            {"name": "ttype", "label": "Tipo", "type": "select", "options": list(S.FIELD_TYPES.items()), "required": True},
            {"name": "help", "label": "Ajuda", "type": "text", "help": "Frase curta que aparece abaixo do campo."},
        ]},
        {"title": "Detalhes do tipo", "help": "Só para listas de opções e ligações.", "fields": [
            {"name": "selection", "label": "Opções", "type": "textarea", "show_if": ("ttype", ("selection",)),
             "placeholder": "novo;Novo\nusado;Usado", "help": "Uma por linha: valor;Rótulo."},
            {"name": "relation", "label": "Liga com", "type": "select", "options": links, "show_if": ("ttype", rel_types)},
            {"name": "inverse", "label": "Campo de volta", "type": "text", "show_if": ("ttype", ("one2many",)),
             "help": "Nome técnico do campo (ligação com um cadastro) do outro modelo que aponta para este."},
        ]},
        {"title": "Regras", "help": "Como o campo se comporta no formulário.", "fields": [
            {"name": "required", "label": "Obrigatório", "type": "checkbox"},
            {"name": "readonly", "label": "Somente leitura", "type": "checkbox"},
            {"name": "indexed", "label": "Busca rápida (índice)", "type": "checkbox",
             "help": "Use em campos muito buscados."},
            {"name": "company_dependent", "label": "Um valor por empresa", "type": "checkbox",
             "help": "Cada empresa vê e grava o seu valor (ex.: preço por loja).",
             "show_if": ("ttype", tuple(t for t in S.FIELD_TYPES if t not in ("one2many", "many2many", "binary")))},
            {"name": "default", "label": "Valor padrão", "type": "text", "help": "Preenchido em registros novos."},
        ]},
        {"title": "Cálculo (opcional)", "help": "Deixe em branco para um campo comum. Use record para ler o registro.",
         "fields": [
            {"name": "related", "label": "Copiar de (relacionado)", "type": "text", "placeholder": "parceiro_id.nome",
             "help": "Caminho com pontos. O tipo vem do campo de origem."},
            {"name": "compute", "label": "Calcular com", "type": "code", "py_model": model,
             "placeholder": "record.preco_base * 1.1", "help": "Uma expressão. Sem import e sem nomes com _."},
            {"name": "depends", "label": "Recalcular quando mudar", "type": "text", "placeholder": "preco_base, x_margem",
             "help": "Campos separados por vírgula."},
            {"name": "store", "label": "Guardar o resultado", "type": "checkbox",
             "help": "Guardado: dá para buscar e ordenar. Não guardado: calcula ao abrir."},
         ]},
    ], "Criar campo")

    def done(v):
        with env_of(ctx) as env:
            S.add_field(env, module=v["module"], model=model, label=v.get("label"), name=v.get("name"),
                        ttype=v.get("ttype"), help=v.get("help"), selection=v.get("selection") or "",
                        relation=v.get("relation"), inverse=v.get("inverse"), required=v.get("required"),
                        readonly=v.get("readonly"), indexed=v.get("indexed"),
                        company_dependent=v.get("company_dependent"), default=v.get("default"),
                        related=v.get("related"), compute=v.get("compute"), depends=v.get("depends") or "",
                        store=bool(v.get("store")))
        toast(request, "success", f"Campo {v.get('label')} criado. Coloque-o numa visão para aparecer na tela.")
        return RedirectResponse(f"/studio/modelos/{model}", status_code=303)

    return await run_wizard(request, ctx, W, {"ttype": "char", "module": mods[0][0], "store": True}, done)


@router.post("/studio/campos/{fid:uuid}/remover")
def campo_remover(request: Request, fid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        row = S._rows(conn, "SELECT model FROM studio_field WHERE id=%s", (fid,))
    back = f"/studio/modelos/{row[0]['model']}" if row else "/studio/modelos"
    try:
        with env_of(ctx) as env:
            S.remove_field(env, fid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        toast(request, "success", "Campo removido.")
    return RedirectResponse(back, status_code=303)


# --------------------------------------------------------------------------- visões
@router.get("/studio/visoes", response_class=HTMLResponse)
def visoes(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    from .busca import Busca

    with db.init_pool().connection() as conn:
        vs = sorted(V.all_views(conn), key=lambda v: (v.model, v.vtype, bool(v.inherit), v.priority))
    filtros = [(f"tipo_{k}", "Tipo de visão", rot, (lambda v, k=k: v.vtype == k)) for k, rot in V.VIEW_TYPES.items()]
    filtros += [("base", "Herança", "Visões base", lambda v: not v.inherit),
                ("herda", "Herança", "Herdam de outra", lambda v: bool(v.inherit)),
                ("studio", "Origem", "Criadas no Studio", lambda v: v.source == "studio"),
                ("arquivo", "Origem", "De arquivo de módulo", lambda v: v.source != "studio"),
                ("ativas", "Situação", "Ativas", lambda v: v.active), ("inativas", "Situação", "Desativadas", lambda v: not v.active)]
    grupos = [("modelo", "Modelo", lambda v: v.model), ("tipo", "Tipo de visão", lambda v: V.VIEW_TYPES.get(v.vtype)),
              ("modulo", "Módulo", lambda v: v.module)]
    busca = Busca(request, vs, textos=lambda v: f"{v.xml_id} {v.name} {v.model} {v.module} {v.inherit or ''}",
                  filtros=filtros, grupos=grupos)
    return render(request, "studio_views.html", ctx, views=busca.rows, grupos=busca.groups, busca=busca,
                  VIEW_TYPES=V.VIEW_TYPES)


def _preview(env, ctx, model: str, vtype: str, root):
    cls = registry.get(model)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    if vtype == "report":
        from ..addons.mooduo_settings.relatorio import PREVIA_CORPO, artigo, layout_efetivo, render_corpo

        lay = layout_efetivo(env)
        sample = env[model].search(limit=1)
        corpo = render_corpo(env, model, sample, root) if sample else PREVIA_CORPO
        return {"report_html": artigo(lay, corpo, V.ler_folha(root))}
    if vtype == "form":
        R = FormHelper(env, cls, root, row={}, submitted=None, names=names, active_company=ctx["active_company"])
        return {"R": R}
    L = ListHelper(env, cls, names=names, active_company=ctx["active_company"])
    from .records import config_for

    L.base = config_for(model)["base"]
    return {"L": L, "sample": env[model].search(limit=3)}


def _voltar(url: str | None) -> str:
    """Endereço da tela de origem (de onde a pessoa veio pela baratinha); só caminhos internos."""
    return url if url and url.startswith("/") and not url.startswith("//") else ""


def _view_page(request, ctx, *, view: V.ViewDef, error=None, ok=None, preview_root=None, is_new=False, voltar=""):
    S = _S()
    with env_of(ctx) as env:
        views = V.all_views(env.conn)
        mods = [m for m in _modules_for(env.conn, view.model) if m[0] != _S().DEFAULT_MODULE] \
            or [(_S().DEFAULT_MODULE, "Personalizações")]
        resolved = preview_root
        if resolved is None:
            try:
                resolved, _p, _e = V.resolve(env.conn, view.model, view.vtype)
            except V.ViewError:
                resolved = None
        prev = _preview(env, ctx, view.model, view.vtype, resolved) if resolved is not None else {}
        flds = S.fields_of(env.conn, view.model)
        anchors = []
        if resolved is not None:
            from .renderer import nested_fields

            skip = nested_fields(resolved)  # colunas de grade não são âncoras do formulário
            for el in resolved.iter():
                if el in skip:
                    continue
                if el.tag == "field" and el.get("name"):
                    anchors.append((f"field:{el.get('name')}", f"Campo {el.get('string') or el.get('name')}"))
                elif el.tag in ("group", "page") and el.get("name"):
                    anchors.append((f"{el.tag}:{el.get('name')}",
                                    f"{'Bloco' if el.tag == 'group' else 'Aba'} {el.get('string') or el.get('name')}"))
        parents = [v for v in views if v.model == view.model and v.vtype == view.vtype and v.xml_id != view.xml_id]
        exts = V.extensions_of(views, view.xml_id) if not view.inherit else []
        folha = None
        if view.vtype == "report" and not view.inherit:
            try:
                raiz = V.parse_arch(view.arch)
            except V.ViewError:
                raiz = None
            folha = V.ler_folha(raiz if raiz is not None and raiz.tag == "report" else None)
        return render(request, "studio_view.html", ctx, v=view, error=error, ok=ok, mods=mods, flds=flds, voltar=voltar,
                      anchors=list(dict.fromkeys(anchors)), parents=parents, exts=exts, is_new=is_new,
                      resolved=V.to_string(resolved) if resolved is not None else "", preview_root=resolved,
                      VIEW_TYPES=V.VIEW_TYPES, folha=folha, papeis=V.PAPER_FORMATS, **prev)


@router.get("/studio/visoes/nova", response_class=HTMLResponse)
def visao_nova(request: Request, model: str = "", vtype: str = "form", inherit: str = "", voltar: str = ""):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    if model not in registry or vtype not in V.VIEW_TYPES:
        toast(request, "error", "Escolha o modelo e o tipo da visão.")
        return RedirectResponse("/studio/visoes", status_code=303)
    with db.init_pool().connection() as conn:
        views = V.all_views(conn)
        mods = [m for m in _modules_for(conn, model) if m[0] != _S().DEFAULT_MODULE]
        prim = V.primary_view(views, model, vtype)
    mods = mods or [(_S().DEFAULT_MODULE, "Personalizações")]  # sem módulo próprio: usa o padrão, criado ao salvar
    inherit = inherit or (prim.xml_id if prim else "")
    if inherit:
        arch = ('<data>\n  <!-- Exemplo: coloca um campo depois do NCM -->\n  <xpath expr="//field[@name=\'nome\']" '
                'position="after">\n  </xpath>\n</data>') if vtype == "form" else \
            '<data>\n  <xpath expr="/%s" position="inside">\n  </xpath>\n</data>' % vtype
    else:
        arch = V.to_string(V.parse_arch(V.default_arch(model, vtype)))
    xml_id = f"{mods[0][0]}.{model.replace('.', '_')}_{vtype}_{uuid.uuid4().hex[:6]}"
    v = V.ViewDef(xml_id=xml_id, model=model, vtype=vtype, arch=arch, module=mods[0][0], inherit=inherit or None,
                  priority=16, name=f"{registry.get(model)._description} ({V.VIEW_TYPES[vtype].lower()})", source="studio")
    return _view_page(request, ctx, view=v, is_new=True, voltar=_voltar(voltar))


@router.get("/studio/visoes/{xml_id}", response_class=HTMLResponse)
def visao_abrir(request: Request, xml_id: str, voltar: str = ""):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        v = V.find_view(V.all_views(conn), xml_id)
    if v is None:
        toast(request, "error", "Visão não encontrada.")
        return RedirectResponse("/studio/visoes", status_code=303)
    return _view_page(request, ctx, view=v, voltar=_voltar(voltar))


def save_view(env, *, xml_id: str, module: str, name: str, model: str, vtype: str, inherit: str | None,
              priority: int, arch: str, view_id=None) -> str:
    S = _S()
    S.require_admin(env)
    conn = env.conn
    S._module_row(conn, module)
    S._need_installed(conn, module)
    owner = S.model_owner(conn, model)
    if owner and owner not in S._closure(conn, module):
        raise S.StudioError(f"O módulo precisa depender de {owner} para mudar visões de {model}.")
    if not name.strip():
        raise S.StudioError("Dê um nome à visão.")
    V.validate_view(conn, model=model, vtype=vtype, arch=arch, inherit=inherit or None, xml_id=xml_id, module=module)
    exists = conn.execute("SELECT id FROM studio_view WHERE xml_id=%s", (xml_id,)).fetchone()
    if exists:
        conn.execute("""UPDATE studio_view SET module=%s, name=%s, inherit_xml_id=%s, priority=%s, arch=%s, updated_at=now()
                        WHERE xml_id=%s""", (module, name.strip(), inherit or None, priority, arch, xml_id))
        S.audit(env, "visão alterada", xml_id, {"modelo": model, "tipo": vtype})
    else:
        if not xml_id.startswith(module + "."):
            raise S.StudioError("O identificador da visão precisa começar com o nome do módulo.")
        conn.execute("""INSERT INTO studio_view (id, module, xml_id, name, model, vtype, inherit_xml_id, priority, arch)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                     (view_id or uuid.uuid4(), module, xml_id, name.strip(), model, vtype, inherit or None, priority, arch))
        S.audit(env, "visão criada", xml_id, {"modelo": model, "tipo": vtype, "herda": inherit})
    S._bump(conn)
    return xml_id


@router.post("/studio/visoes/salvar", response_class=HTMLResponse)
async def visao_salvar(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    form = await request.form()
    try:
        priority = int(form.get("priority") or 16)
    except ValueError:
        priority = 16
    v = V.ViewDef(xml_id=form.get("xml_id") or "", model=form.get("model") or "", vtype=form.get("vtype") or "form",
                  arch=form.get("arch") or "", module=form.get("module") or "", inherit=form.get("inherit") or None,
                  priority=priority, name=form.get("name") or "",
                  source="arquivo" if form.get("override") == "1" else "studio",
                  modified=form.get("override") == "1")
    if v.vtype == "report" and not v.inherit and form.get("paper"):
        try:
            v.arch = V.aplicar_folha(
                v.arch, paper=form.get("paper") or "A4", orientation=form.get("orientation") or "portrait",
                width=form.get("page_width"), height=form.get("page_height"),
                margin_top=form.get("margin_top"), margin_right=form.get("margin_right"),
                margin_bottom=form.get("margin_bottom"), margin_left=form.get("margin_left"))
        except V.ViewError as exc:
            return _view_page(request, ctx, view=v, error=str(exc), is_new=form.get("is_new") == "1",
                              voltar=_voltar(form.get("voltar")))
    is_new = form.get("is_new") == "1"
    voltar = _voltar(form.get("voltar"))
    if v.model not in registry:
        toast(request, "error", "Modelo não encontrado.")
        return RedirectResponse("/studio/visoes", status_code=303)
    if form.get("acao") == "validar":
        try:
            with env_of(ctx) as env:
                root = V.validate_view(env.conn, model=v.model, vtype=v.vtype, arch=v.arch, inherit=v.inherit,
                                       xml_id=v.xml_id, module=v.module,
                                       priority=priority if form.get("override") == "1" else None)
        except V.ViewError as e:
            return _view_page(request, ctx, view=v, error=str(e), is_new=is_new, voltar=voltar)
        return _view_page(request, ctx, view=v, ok="Tudo certo. Veja a prévia abaixo; clique em Salvar para aplicar.",
                          preview_root=root, is_new=is_new, voltar=voltar)
    try:
        with env_of(ctx) as env:
            if form.get("override") == "1":
                _S().save_view_override(env, v.xml_id, v.arch)
            else:
                module = v.module
                if module == _S().DEFAULT_MODULE:
                    module = _S().ensure_default_module(env, v.model)
                save_view(env, xml_id=v.xml_id, module=module, name=v.name, model=v.model, vtype=v.vtype,
                          inherit=v.inherit, priority=priority, arch=v.arch)
    except Exception as exc:  # noqa: BLE001
        return _view_page(request, ctx, view=v, error=friendly_error(exc), is_new=is_new, voltar=voltar)
    toast(request, "success", "Visão salva. A tela já usa a nova arquitetura.")
    from urllib.parse import quote

    return RedirectResponse(f"/studio/visoes/{v.xml_id}" + (f"?voltar={quote(voltar, safe='')}" if voltar else ""),
                            status_code=303)


@router.post("/studio/visoes/{xml_id}/restaurar")
def visao_restaurar(request: Request, xml_id: str):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            _S().restore_view_override(env, xml_id)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        toast(request, "success", "Visão restaurada: voltou a ser como no arquivo do módulo.")
    return RedirectResponse(f"/studio/visoes/{xml_id}", status_code=303)


def add_field_to_view(env, *, module: str, model: str, vtype: str, field: str, position: str, anchor: str) -> str:
    """Ajudante "adicionar campo": cria (ou completa) a extensão do módulo para esta visão."""
    S = _S()
    if field not in registry.get(model)._fields:
        raise S.StudioError("Escolha um campo do modelo.")
    if position not in ("after", "before", "inside"):
        raise S.StudioError("Escolha onde colocar o campo.")
    views = V.all_views(env.conn)
    prim = V.primary_view(views, model, vtype)
    if prim is None:
        raise S.StudioError("Este modelo ainda não tem visão deste tipo. Crie uma visão primeiro.")
    kind, _, aname = anchor.partition(":")
    if vtype == "form":
        if not aname:  # sem lugar escolhido: bloco "Mais informações" no fim da folha
            root, _p, _e = V.resolve(env.conn, model, vtype, views=views)
            if root.find(".//group[@name='x_studio']") is not None:
                spec = f'<xpath expr="//group[@name=\'x_studio\']" position="inside"><field name="{field}"/></xpath>'
            else:
                where = "//sheet" if root.find(".//sheet") is not None else "/form"
                spec = (f'<xpath expr="{where}" position="inside"><group name="x_studio" string="Mais informações">'
                        f'<field name="{field}"/></group></xpath>')
        elif kind not in ("field", "group", "page"):
            raise S.StudioError("Escolha perto de qual campo, bloco ou aba.")
        else:
            if kind == "group":
                position = "inside" if position not in ("after", "before") else position
                inner = f'<field name="{field}"/>' if position == "inside" else f'<group><field name="{field}"/></group>'
            elif kind == "page":
                inner = f'<group><field name="{field}"/></group>' if position == "inside" else None
                if inner is None:
                    raise S.StudioError("Numa aba, escolha \"dentro\".")
            else:
                inner = f'<field name="{field}"/>'
            spec = f'<xpath expr="//{kind}[@name=\'{aname}\']" position="{position}">{inner}</xpath>'
    else:
        if kind == "field" and aname:
            spec = f'<xpath expr="//field[@name=\'{aname}\']" position="{position}"><field name="{field}"/></xpath>'
        else:
            target = "//t[@t-name='card']" if vtype == "kanban" else f"/{vtype}"
            spec = f'<xpath expr="{target}" position="inside"><field name="{field}"/></xpath>'
    xml_id = f"{module}.{model.replace('.', '_')}_{vtype}_studio"
    ext = V.find_view(views, xml_id)
    if ext is not None:
        root = V.parse_arch(ext.arch)
        if root.tag != "data":
            new = V.ET.Element("data")
            new.append(root)
            root = new
        root.append(V.parse_arch(spec))
        arch = V.to_string(root)
    else:
        arch = V.to_string(V.parse_arch(f"<data>{spec}</data>"))
    label = registry.get(model)._description or model
    save_view(env, xml_id=xml_id, module=module, name=f"{label} ({V.VIEW_TYPES[vtype].lower()}) — Studio", model=model,
              vtype=vtype, inherit=prim.xml_id, priority=90, arch=arch)
    return xml_id


@router.post("/studio/visoes/adicionar-campo")
async def visao_adicionar_campo(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    form = await request.form()
    back = form.get("back") or "/studio/visoes"
    back = back if back.startswith("/studio/") else "/studio/visoes"
    try:
        with env_of(ctx) as env:
            modulo = form.get("module") or ""
            if not modulo or modulo == _S().DEFAULT_MODULE:
                modulo = _S().ensure_default_module(env, form.get("model") or "")
            xml_id = add_field_to_view(env, module=modulo, model=form.get("model") or "",
                                       vtype=form.get("vtype") or "form", field=form.get("field") or "",
                                       position=form.get("position") or "after", anchor=form.get("anchor") or "")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(back, status_code=303)
    toast(request, "success", "Campo colocado na visão.")
    return RedirectResponse(f"/studio/visoes/{xml_id}", status_code=303)


@router.post("/studio/visoes/{xml_id}/remover")
def visao_remover(request: Request, xml_id: str):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    try:
        with env_of(ctx) as env:
            kids = env.conn.execute("SELECT count(*) FROM studio_view WHERE inherit_xml_id=%s", (xml_id,)).fetchone()[0]
            if kids:
                raise S.StudioError("Outras visões herdam desta. Remova-as antes.")
            n = env.conn.execute("DELETE FROM studio_view WHERE xml_id=%s", (xml_id,)).rowcount
            if not n:
                raise S.StudioError("Só visões criadas no Studio podem ser removidas.")
            S.audit(env, "visão removida", xml_id)
            S._bump(env.conn)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(f"/studio/visoes/{xml_id}", status_code=303)
    toast(request, "success", "Visão removida.")
    return RedirectResponse("/studio/visoes", status_code=303)


# --------------------------------------------------------------------------- auditoria
@router.get("/studio/auditoria", response_class=HTMLResponse)
def auditoria(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        rows = _S()._rows(conn, "SELECT * FROM studio_audit ORDER BY id DESC LIMIT 200")
    return render(request, "studio_audit.html", ctx, rows=rows, plural=plural)


# --------------------------------------------------------------------------- terminal e campos para o editor
def _campos_modelo(model: str) -> list[dict]:
    from ..orm.safe_api import DENIED_FIELDS

    if model not in registry:
        return []
    cls = registry[model]
    out = [{"name": name, "label": f.string or name, "type": f.ttype}
           for name, f in cls._fields.items() if name not in DENIED_FIELDS]
    out.sort(key=lambda x: x["name"])
    return out


@router.get("/api/dev/campos")
def dev_campos(request: Request, model: str = ""):
    try:
        admin_ctx(request)
    except NotAdmin:
        return JSONResponse({"ok": False, "fields": []}, status_code=403)
    if model not in registry:
        return JSONResponse({"ok": False, "fields": []}, status_code=404)
    return JSONResponse({"ok": True, "fields": _campos_modelo(model),
                         "methods": ["write", "archive", "mapped", "ensure_one", "ids", "display_name"]})


@router.get("/studio/terminal", response_class=HTMLResponse)
def terminal(request: Request, model: str = "core.produto", id: str = ""):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    if model not in registry:
        model = "core.produto" if "core.produto" in registry else next(iter(registry))
    modelos = sorted((n, registry[n]._description or n) for n in registry)
    return render(request, "studio_terminal.html", ctx, model=model, rid=id, modelos=modelos,
                  codigo=request.query_params.get("codigo") or "for record in self:\n    log(record.display_name)\n",
                  saida="", erro="")


@router.post("/studio/terminal", response_class=HTMLResponse)
async def terminal_rodar(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    from ..orm import Filter
    from ..orm.safe_api import names_for
    from ..orm.safe_eval import SandboxError, safe_exec

    form = await request.form()
    model = str(form.get("model") or "")
    rid = str(form.get("id") or "")
    codigo = str(form.get("codigo") or "")
    gravar = form.get("gravar") == "1"
    modelos = sorted((n, registry[n]._description or n) for n in registry)
    saida, erro = "", ""
    if model not in registry:
        erro = "Escolha um modelo da lista."
    else:
        try:
            with env_of(ctx) as env:
                M = env[model]
                recs = M.browse([])
                if rid:
                    try:
                        recs = M.browse([uuid.UUID(rid)])
                    except ValueError:
                        recs = M.browse([])
                if not recs:
                    recs = M.search(Filter.TRUE, limit=20)
                log: list[str] = []
                names = names_for(env, recs, writable=gravar, log=log)
                names["self"] = names["records"]
                scope = safe_exec(codigo, names)
                linhas = list(log)
                if "resultado" in scope:
                    linhas.append("resultado = " + _py_txt(scope["resultado"]))
                if not linhas:
                    linhas.append(f"self tem {len(recs)} {'registro' if len(recs) == 1 else 'registros'}. "
                                  "Use log(record.nome) ou resultado = record.nome para ver um valor.")
                saida = "\n".join(linhas)
        except SandboxError as exc:
            erro = str(exc)
        except Exception as exc:  # noqa: BLE001
            erro = friendly_error(exc)
    return render(request, "studio_terminal.html", ctx, model=model if model in registry else "",
                  rid=rid, modelos=modelos, codigo=codigo, saida=saida, erro=erro, gravar=gravar)


def _py_txt(v) -> str:
    if isinstance(v, (str, int, float, bool)) or v is None:
        return repr(v)
    return str(v)
