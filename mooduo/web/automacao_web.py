"""Técnico › Automação, como no Odoo: Ações do servidor, Ações programadas e Regras de automação.

Cada uma tem lista e formulário único (nada de assistente em passos). Só administradores; toda mudança
fica na auditoria do Studio.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import clock
from ..orm import fields as F
from ..orm import registry
from ..orm.safe_api import OP_LABELS
from .app import _tz, db, env_of, friendly_error, plural, render, toast
from .busca import Busca
from .studio_form import Ficha, domain_rows, domain_tuples
from .studio_web import NotAdmin, _A, _S, _deny, _modules_for, admin_ctx

router = APIRouter()


def _AU():
    from ..addons.mooduo_studio import automacao as AU

    return AU


# --------------------------------------------------------------------------- apoio
def _models(conn) -> list[tuple]:
    """Cadastros que uma ação pode usar: os editáveis no Studio e os liberados para automação."""
    out = [(m["model"], m["label"]) for m in _S().editable_models(conn) if m.get("installed", True)]
    ja = {m for m, _ in out}
    for nome in sorted(_A().ACTION_MODELS):
        if nome not in ja and nome in registry:
            out.append((nome, registry.get(nome)._description or nome))
    fiscal = _A().MODELO_FISCAL_PENDENTES        # só para a ação nativa de transmitir pendentes
    if fiscal not in ja and fiscal in registry:
        out.append((fiscal, registry.get(fiscal)._description or fiscal))
    return out


def _model_fields(model: str, only=None) -> list[tuple]:
    """Campos de um modelo para escolher no filtro: (nome, "Rótulo (nome)")."""
    cls = registry.get(model) if model in registry else None
    if cls is None:
        return []
    skip = {"id", "origin_node_id", "version", "cloud_version", "hlc", "sync_status", "local_created_at",
            "local_updated_at", "cloud_synced_at", "deleted_at", "shared",
            "xml_assinado", "xml_autorizado", "xml"}
    out = []
    for n, f in cls._fields.items():
        if n in skip or isinstance(f, (F.Binary, F.Json, F.One2many, F.Many2many)) or not f.column:
            continue
        if only and not isinstance(f, only):
            continue
        out.append((n, f"{f.string or n} ({n})"))
    return sorted(out, key=lambda x: x[1].lower())


def _ops() -> list[tuple]:
    return [("", "—")] + list(OP_LABELS.items())


def _local(v: dt.datetime | None) -> str:
    if not v:
        return ""
    return v.astimezone(ZoneInfo(_tz.get())).strftime("%Y-%m-%dT%H:%M")


def _parse_local(texto: str | None) -> dt.datetime | None:
    if not texto:
        return None
    try:
        return dt.datetime.fromisoformat(texto).replace(tzinfo=ZoneInfo(_tz.get())).astimezone(dt.timezone.utc)
    except ValueError:
        raise ValueError("Próxima execução: use uma data e hora válidas.") from None


def _fmt(v: dt.datetime | None) -> str:
    from .app import fmt_dt

    return fmt_dt(v) if v else ""


def _com_padrao(conn, model: str | None = None) -> list[tuple]:
    """Módulos para escolher; vazio = Personalizações (criado sozinho)."""
    return [("", "Personalizações (padrão)")] + [m for m in _modules_for(conn, model) if m[0] != _S().DEFAULT_MODULE]


def _modulo(env, v: dict, model: str | None) -> str:
    return v.get("module") or _S().ensure_default_module(env, model)


def _actions_of(conn, model: str, exclude=None) -> list[tuple]:
    return [(str(a["id"]), a["name"]) for a in _A().actions(conn) if a["model"] == model and a["id"] != exclude]


def _all_actions(conn) -> list[tuple]:
    return [(str(a["id"]), f"{a['name']} ({a['model']})") for a in _A().actions(conn)]


async def _tela(request: Request, ctx: dict, build, defaults: dict, salvar):
    """GET mostra; POST recarrega (trocou o modelo), valida e salva. ``build(valores)`` monta o formulário."""
    if request.method == "GET":
        return build(defaults).page(request, ctx, defaults)
    form = await request.form()
    pre = {**defaults, **{k: form.get(k) for k in ("model", "kind", "trigger") if k in form}}
    ficha = build(pre)
    values = ficha.read(form, pre)
    if "__recarregar" in form:
        return ficha.page(request, ctx, values)
    err = ficha.missing(values)
    if err:
        return ficha.page(request, ctx, values, err)
    try:
        return salvar(values)
    except Exception as exc:  # noqa: BLE001
        return ficha.page(request, ctx, values, friendly_error(exc))


def _lista(request, ctx, *, title, base_url, new_url, columns, busca, linha, empty_title, empty_text):
    """Lista no padrão Odoo: ``busca`` filtra e agrupa as linhas cruas; ``linha(raw)`` monta a linha da tabela."""
    rows = [linha(r) for r in busca.rows]
    grupos = [(label, [linha(r) for r in rs]) for label, rs in busca.groups] if busca.groups else None
    return render(request, "studio_list.html", ctx, title=title, base_url=base_url, new_url=new_url, columns=columns,
                  rows=rows, grupos=grupos, busca=busca, empty_title=empty_title, empty_text=empty_text, plural=plural)


def _sim_nao(v) -> dict:
    return {"text": "Sim", "badge": "ok"} if v else {"text": "Não", "badge": "muted"}


# =========================================================================== ações do servidor
def _ficha_acao(conn, values: dict, aid=None) -> Ficha:
    A = _A()
    model = values.get("model") or "core.produto"
    models = _models(conn)
    campos = _model_fields(model)
    # Documento fiscal emitido só tem a ação nativa de transmitir pendentes; nos demais modelos ela não aparece.
    tipos = ([("fiscal_pendentes", A.KINDS["fiscal_pendentes"])] if model == A.MODELO_FISCAL_PENDENTES
             else [(k, v) for k, v in A.KINDS.items() if k != "fiscal_pendentes"])
    spec = {
        "title": {"name": "name", "label": "Nome da ação", "placeholder": "ex.: Marcar como revisado"},
        "groups": [
            {"title": "Ação", "fields": [
                {"name": "model", "label": "Modelo", "type": "select", "options": models, "required": True, "reload": True},
                {"name": "kind", "label": "Tipo de ação", "type": "select", "options": tipos,
                 "required": True},
                {"name": "module", "label": "Módulo", "type": "select", "options": _com_padrao(conn, model),
                 "help": "Em branco usa o módulo Personalizações."},
            ]},
            {"title": "Opções", "fields": [
                {"name": "active", "label": "Ativa", "type": "checkbox"},
                {"name": "binding", "label": "Ação contextual", "type": "checkbox",
                 "help": "Aparece no menu Ação da lista e do formulário do modelo."},
            ]},
        ],
        "pages": [
            {"key": "codigo", "label": "Código", "show_if": ("kind", ["codigo"]), "fields": [
                {"name": "code", "label": "Código", "type": "code", "rows": 14, "py_model": model,
                 "placeholder": "for r in records:\n    r.x_contador = (r.x_contador or 0) + 1\nlog('feito')",
                 "help": "Sem import e sem nomes com _. Use records, record, env e log('texto')."}]},
            {"key": "atribuicoes", "label": "Atribuições", "show_if": ("kind", ["atualizar", "criar"]), "fields": [
                {"name": "target_model", "label": "Criar em", "type": "select", "options": models,
                 "show_if": ("kind", ["criar"])},
                {"name": "assignments", "label": "Campos e valores", "type": "code", "py_model": model,
                 "placeholder": "x_revisado = True\nx_nota = 'Revisado por ' + env.company.razao_social",
                 "help": "Um por linha: campo = expressão. Use record para ler o registro (ex.: record.preco_base * 1.1)."}]},
            {"key": "acoes", "label": "Ações", "show_if": ("kind", ["varias"]), "fields": [
                {"name": "child_ids", "label": "Ações a executar", "type": "checklist", "item_label": "Ação",
                 "options": _actions_of(conn, model, aid), "required": False,
                 "empty": "Ainda não há outras ações deste modelo. Crie-as primeiro.",
                 "help": "Marque as ações e dê a ordem (1, 2, 3…). Todas precisam ser do mesmo modelo."}]},
            {"key": "enviar", "label": "Envio", "show_if": ("kind", ["enviar"]), "fields": [
                {"name": "note_enviar", "label": "Sem configuração", "type": "note",
                 "help": "Gera de novo o evento de cada registro na fila de envio para a nuvem."}]},
            {"key": "fiscal", "label": "Notas pendentes", "show_if": ("kind", ["fiscal_pendentes"]), "fields": [
                {"name": "note_fiscal", "label": "Sem configuração", "type": "note",
                 "help": "Transmite as NF-e/NFC-e pendentes da empresa (contingência, fila e retorno "
                         "desconhecido), consultando a chave na SEFAZ antes de cada envio para não duplicar. "
                         "Rejeitada só é consultada: a correção é emitir de novo pela origem. Agende em "
                         "Ações programadas ou ligue na tela Fiscal › Notas pendentes."}]},
            {"key": "filtro", "label": "Filtro", "show_if": ("kind", ["atualizar", "criar", "codigo", "enviar", "fiscal_pendentes"]),
             "fields": [{"name": "domain", "label": "Só nos registros em que", "type": "domain", "fields": campos,
                         "ops": _ops(), "help": "Opcional. A ação só mexe nos registros que passarem."}]},
        ],
    }
    return Ficha("acao", values.get("name") or "Nova ação do servidor", [], "", spec, new=aid is None)


def _defaults_acao(conn, model=None) -> dict:
    return {"model": model or "core.produto", "kind": "atualizar", "active": True, "binding": True,
            "module": "", "domain": [], "child_ids": []}


def _salvar_acao(request, ctx, aid=None):
    A = _A()

    def salvar(v):
        domain = A.parse_conditions(domain_tuples(v.get("domain")))
        with env_of(ctx) as env:
            novo = A.save_action(env, module=_modulo(env, v, v["model"]), name=v.get("name") or "", model=v["model"], kind=v["kind"],
                                 target_model=v.get("target_model") or None, assignments=v.get("assignments") or "",
                                 code=v.get("code"), binding=bool(v.get("binding")), domain=domain,
                                 child_ids=v.get("child_ids") or [], active=bool(v.get("active")), action_id=aid)
        toast(request, "success", "Ação salva.")
        return RedirectResponse(f"/studio/acoes/{novo}", status_code=303)
    return salvar


@router.get("/studio/acoes", response_class=HTMLResponse)
def acoes(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    A, S = _A(), _S()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, "SELECT a.*, s.state FROM studio_action a LEFT JOIN mooduo_module_state s ON s.name=a.module"
                             " ORDER BY a.model, a.sequence, a.created_at")
    filtros = [(f"tipo_{k}", "Tipo de ação", rot, (lambda r, k=k: r["kind"] == k)) for k, rot in A.KINDS.items()]
    filtros += [("ativas", "Situação", "Ativas", lambda r: r["active"]),
                ("inativas", "Situação", "Desativadas", lambda r: not r["active"]),
                ("contextual", "Menu Ação", "Ação contextual", lambda r: r["binding"])]
    grupos = [("modelo", "Modelo", lambda r: r["model"]), ("tipo", "Tipo de ação", lambda r: A.KINDS.get(r["kind"])),
              ("modulo", "Módulo", lambda r: r["module"])]
    busca = Busca(request, rows, textos=lambda r: f"{r['name']} {r['model']} {r['module']}", filtros=filtros, grupos=grupos)

    def linha(a):
        return {"href": f"/studio/acoes/{a['id']}", "muted": a["state"] != "installed" or not a["active"],
                "cells": [a["name"], a["model"], A.KINDS.get(a["kind"], a["kind"]), a["module"],
                          {"text": "Contextual", "badge": "ok"} if a["binding"] else "", _sim_nao(a["active"])]}
    cols = [{"label": "Nome da ação"}, {"label": "Modelo"}, {"label": "Tipo de ação"}, {"label": "Módulo"},
            {"label": "Menu Ação"}, {"label": "Ativa"}]
    return _lista(request, ctx, title="Ações do servidor", base_url="/studio/acoes", new_url="/studio/acoes/nova",
                  columns=cols, busca=busca, linha=linha, empty_title="Nenhuma ação do servidor ainda.",
                  empty_text="Crie uma ação para atualizar campos, criar registros, rodar código ou reenviar dados para a nuvem.")


@router.get("/studio/acoes/nova", response_class=HTMLResponse)
@router.post("/studio/acoes/nova", response_class=HTMLResponse)
async def acao_nova(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        defaults = _defaults_acao(conn, request.query_params.get("model"))

        def build(values):
            f = _ficha_acao(conn, values)
            f.action, f.crumbs = "/studio/acoes/nova", [("Ações do servidor", "/studio/acoes"), ("Novo", None)]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_acao(request, ctx))


@router.get("/studio/acoes/{aid:uuid}", response_class=HTMLResponse)
@router.post("/studio/acoes/{aid:uuid}", response_class=HTMLResponse)
async def acao_editar(request: Request, aid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, "SELECT * FROM studio_action WHERE id=%s", (aid,))
        if not rows:
            toast(request, "error", "Ação não encontrada.")
            return RedirectResponse("/studio/acoes", status_code=303)
        a = rows[0]
        kids = [str(r[0]) for r in conn.execute(
            "SELECT child_id FROM studio_action_child WHERE action_id=%s ORDER BY sequence", (aid,))]
        defaults = {"name": a["name"], "module": a["module"], "model": a["model"], "kind": a["kind"], "active": a["active"],
                    "binding": a["binding"], "target_model": a["target_model"], "code": a["code"] or "",
                    "assignments": "\n".join(f"{x['campo']} = {x['valor'] if x.get('tipo') == 'expressao' else json.dumps(x['valor'])}"
                                             for x in a["assignments"]),
                    "domain": domain_rows(a["domain"]), "child_ids": kids}

        def build(values):
            f = _ficha_acao(conn, values, aid)
            f.action = f"/studio/acoes/{aid}"
            f.crumbs = [("Ações do servidor", "/studio/acoes"), (a["name"], None)]
            f.buttons = [("Remover", f"/studio/acoes/{aid}/remover",
                          "Esta ação deixa de existir. Os registros não mudam.", True)]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_acao(request, ctx, aid))


@router.post("/studio/acoes/{aid:uuid}/remover")
def acao_remover(request: Request, aid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            _A().delete_action(env, aid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(f"/studio/acoes/{aid}", status_code=303)
    toast(request, "success", "Ação removida.")
    return RedirectResponse("/studio/acoes", status_code=303)


# =========================================================================== ações programadas
def _ficha_cron(conn, ctx, values: dict, cid=None) -> Ficha:
    AU = _AU()
    spec = {
        "title": {"name": "name", "label": "Nome da ação programada", "placeholder": "ex.: Reenviar pendentes toda noite"},
        "groups": [
            {"title": "O que roda", "fields": [
                {"name": "action_id", "label": "Ação do servidor", "type": "select", "options": _all_actions(conn),
                 "required": True, "help": "Roda nos registros do modelo que passarem no filtro da ação."},
                {"name": "company_id", "label": "Empresa", "type": "select", "required": True,
                 "options": [(str(c["id"]), c["nome"]) for c in ctx["companies"]]},
                {"name": "module", "label": "Módulo", "type": "select", "options": _com_padrao(conn),
                 "help": "Em branco usa o módulo Personalizações."},
            ]},
            {"title": "Quando roda", "fields": [
                {"name": "interval_number", "label": "Repetir a cada", "type": "number", "required": True},
                {"name": "interval_type", "label": "Unidade", "type": "select", "options": list(AU.UNITS.items()),
                 "required": True},
                {"name": "next_run", "label": "Próxima execução", "type": "datetime", "required": True},
                {"name": "priority", "label": "Prioridade", "type": "number",
                 "help": "Quando várias vencem juntas, a de menor número roda primeiro."},
                {"name": "active", "label": "Ativa", "type": "checkbox"},
            ]},
        ],
    }
    return Ficha("agendada", values.get("name") or "Nova ação programada", [], "", spec, new=cid is None)


def _salvar_cron(request, ctx, cid=None):
    def salvar(v):
        with env_of(ctx) as env:
            modelo = next((a["model"] for a in _A().actions(env.conn) if str(a["id"]) == str(v.get("action_id"))), None)
            novo = _AU().save_cron(env, module=_modulo(env, v, modelo), name=v.get("name") or "", action_id=v.get("action_id"),
                                   company_id=v.get("company_id"), interval_number=int(v.get("interval_number") or 0),
                                   interval_type=v.get("interval_type"), next_run=_parse_local(v.get("next_run")),
                                   active=bool(v.get("active")), priority=int(v.get("priority") or 5), cron_id=cid)
        toast(request, "success", "Ação programada salva.")
        return RedirectResponse(f"/studio/agendadas/{novo}", status_code=303)
    return salvar


@router.get("/studio/agendadas", response_class=HTMLResponse)
def agendadas(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S, AU = _S(), _AU()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, """SELECT c.*, a.name AS acao, coalesce(e.nome_fantasia, e.razao_social) AS empresa
                                  FROM studio_cron c JOIN studio_action a ON a.id=c.action_id
                                  JOIN core_company e ON e.id=c.company_id ORDER BY c.priority, c.next_run""")
    filtros = [("ativas", "Situação", "Ativas", lambda r: r["active"]),
               ("inativas", "Situação", "Desativadas", lambda r: not r["active"]),
               ("erro", "Execução", "Com erro na última", lambda r: r["last_status"] == "erro"),
               ("ok", "Execução", "Última sem erro", lambda r: r["last_status"] == "ok"),
               ("nunca", "Execução", "Nunca rodou", lambda r: not r["last_run"])]
    grupos = [("empresa", "Empresa", lambda r: r["empresa"]), ("acao", "Ação do servidor", lambda r: r["acao"]),
              ("unidade", "Unidade", lambda r: AU.UNITS.get(r["interval_type"]))]
    busca = Busca(request, rows, textos=lambda r: f"{r['name']} {r['acao']} {r['empresa']}", filtros=filtros, grupos=grupos)

    def linha(c):
        ultima = {"text": "Erro", "badge": "err"} if c["last_status"] == "erro" else \
            ({"text": _fmt(c["last_run"]), "badge": "ok"} if c["last_run"] else "")
        return {"href": f"/studio/agendadas/{c['id']}", "muted": not c["active"],
                "cells": [c["name"], c["acao"], c["empresa"],
                          f"{c['interval_number']} {AU.UNITS[c['interval_type']].lower()}", _fmt(c["next_run"]),
                          ultima, _sim_nao(c["active"])]}
    cols = [{"label": "Nome"}, {"label": "Ação do servidor"}, {"label": "Empresa"}, {"label": "Repete a cada"},
            {"label": "Próxima execução"}, {"label": "Última execução"}, {"label": "Ativa"}]
    return _lista(request, ctx, title="Ações programadas", base_url="/studio/agendadas", new_url="/studio/agendadas/nova",
                  columns=cols, busca=busca, linha=linha, empty_title="Nenhuma ação programada ainda.",
                  empty_text="Programe uma ação do servidor para rodar sozinha de tempos em tempos.")


@router.get("/studio/agendadas/nova", response_class=HTMLResponse)
@router.post("/studio/agendadas/nova", response_class=HTMLResponse)
async def agendada_nova(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        if not _all_actions(conn):
            toast(request, "error", "Crie uma ação do servidor antes de programá-la.")
            return RedirectResponse("/studio/acoes/nova", status_code=303)
        defaults = {"module": "", "company_id": str(ctx["company_id"]), "interval_number": 1,
                    "interval_type": "horas", "active": False, "priority": 5,
                    "next_run": _local(clock.now() + dt.timedelta(hours=1))}

        def build(values):
            f = _ficha_cron(conn, ctx, values)
            f.action, f.crumbs = "/studio/agendadas/nova", [("Ações programadas", "/studio/agendadas"), ("Nova", None)]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_cron(request, ctx))


@router.get("/studio/agendadas/{cid:uuid}", response_class=HTMLResponse)
@router.post("/studio/agendadas/{cid:uuid}", response_class=HTMLResponse)
async def agendada_editar(request: Request, cid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, "SELECT * FROM studio_cron WHERE id=%s", (cid,))
        if not rows:
            toast(request, "error", "Ação programada não encontrada.")
            return RedirectResponse("/studio/agendadas", status_code=303)
        c = rows[0]
        defaults = {"name": c["name"], "module": c["module"], "action_id": str(c["action_id"]),
                    "company_id": str(c["company_id"]), "interval_number": c["interval_number"],
                    "interval_type": c["interval_type"], "next_run": _local(c["next_run"]), "priority": c["priority"],
                    "active": c["active"]}

        def build(values):
            f = _ficha_cron(conn, ctx, values, cid)
            f.action = f"/studio/agendadas/{cid}"
            f.crumbs = [("Ações programadas", "/studio/agendadas"), (c["name"], None)]
            f.statusbar = [("Executar agora", f"/studio/agendadas/{cid}/executar", None)]
            f.buttons = [("Remover", f"/studio/agendadas/{cid}/remover", "Esta ação programada deixa de existir.", True)]
            if c["last_status"] == "erro":
                f.alerts = [("danger", f"A última execução ({_fmt(c['last_run'])}) falhou: {c['last_error']}")]
            elif c["last_run"]:
                f.alerts = [("info", f"Última execução em {_fmt(c['last_run'])}: tudo certo.")]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_cron(request, ctx, cid))


@router.post("/studio/agendadas/{cid:uuid}/executar")
def agendada_executar(request: Request, cid: uuid.UUID):
    try:
        admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        r = _AU().run_cron(conn, cid, forced=True)
    if r["status"] == "ok":
        toast(request, "success", f"Executada: {plural(r['n'], 'registro', 'registros')}. " + " ".join(r["log"][:3]))
    else:
        toast(request, "error", f"A execução falhou e nada foi gravado: {r['erro']}")
    return RedirectResponse(f"/studio/agendadas/{cid}", status_code=303)


@router.post("/studio/agendadas/{cid:uuid}/remover")
def agendada_remover(request: Request, cid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            _AU().delete_cron(env, cid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(f"/studio/agendadas/{cid}", status_code=303)
    toast(request, "success", "Ação programada removida.")
    return RedirectResponse("/studio/agendadas", status_code=303)


# =========================================================================== regras de automação
def _ficha_regra(conn, values: dict, rid=None) -> Ficha:
    AU = _AU()
    model = values.get("model") or "core.produto"
    models = _models(conn)
    campos = _model_fields(model)
    datas = _model_fields(model, only=(F.Date, F.Datetime))
    spec = {
        "title": {"name": "name", "label": "Nome da regra", "placeholder": "ex.: Avisar quando o preço passar de 100"},
        "groups": [
            {"title": "Regra", "fields": [
                {"name": "model", "label": "Modelo", "type": "select", "options": models, "required": True, "reload": True},
                {"name": "trigger", "label": "Gatilho", "type": "select", "options": list(AU.TRIGGERS.items()),
                 "required": True},
                {"name": "module", "label": "Módulo", "type": "select", "options": _com_padrao(conn, model),
                 "help": "Em branco usa o módulo Personalizações."},
            ]},
            {"title": "Opções", "fields": [{"name": "active", "label": "Ativa", "type": "checkbox"}]},
        ],
        "pages": [
            {"key": "acoes", "label": "Ações a executar", "fields": [
                {"name": "action_ids", "label": "Ações do servidor", "type": "checklist", "item_label": "Ação", "required": True,
                 "options": _actions_of(conn, model), "empty": "Crie primeiro uma ação do servidor deste modelo.",
                 "help": "Rodam em ordem, uma depois da outra, nos registros que passarem nos filtros."}]},
            {"key": "gatilho", "label": "Gatilho", "show_if": ("trigger", ["ao_alterar"]), "fields": [
                {"name": "trigger_fields", "label": "Quando mudar", "type": "checklist", "item_label": "Campo",
                 "options": campos, "help": "Opcional: só dispara se algum destes campos mudou."},
                {"name": "pre_domain", "label": "Antes da atualização", "type": "domain", "fields": campos, "ops": _ops(),
                 "help": "Opcional: o registro já precisava ser assim antes de mudar."}]},
            {"key": "tempo", "label": "Tempo", "show_if": ("trigger", ["por_tempo"]), "fields": [
                {"name": "time_field", "label": "Campo de data", "type": "select", "options": datas,
                 "help": "Só campos de data ou de data e hora."},
                {"name": "delay_number", "label": "Atraso", "type": "number"},
                {"name": "delay_unit", "label": "Unidade", "type": "select", "options": list(AU.UNITS.items())},
                {"name": "delay_direction", "label": "Quando", "type": "select", "options": list(AU.DIRECTIONS.items()),
                 "help": "Ex.: 2 dias depois da data do campo."}]},
            {"key": "filtro", "label": "Aplicar em", "fields": [
                {"name": "domain", "label": "Só nos registros em que", "type": "domain", "fields": campos, "ops": _ops(),
                 "help": "Opcional: depois da mudança, o registro precisa passar neste filtro."}]},
        ],
    }
    return Ficha("regra", values.get("name") or "Nova regra de automação", [], "", spec, new=rid is None)


def _salvar_regra(request, ctx, rid=None):
    A = _A()

    def salvar(v):
        with env_of(ctx) as env:
            novo = _AU().save_automation(
                env, module=_modulo(env, v, v["model"]), name=v.get("name") or "", model=v["model"], trigger=v["trigger"],
                action_ids=v.get("action_ids") or [], domain=A.parse_conditions(domain_tuples(v.get("domain"))),
                pre_domain=A.parse_conditions(domain_tuples(v.get("pre_domain"))),
                trigger_fields=v.get("trigger_fields") or [], time_field=v.get("time_field") or None,
                delay_number=int(v.get("delay_number") or 0), delay_unit=v.get("delay_unit") or "dias",
                delay_direction=v.get("delay_direction") or "depois", active=bool(v.get("active")), automation_id=rid)
        toast(request, "success", "Regra salva.")
        return RedirectResponse(f"/studio/automacoes/{novo}", status_code=303)
    return salvar


@router.get("/studio/automacoes", response_class=HTMLResponse)
def regras(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S, AU = _S(), _AU()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, """SELECT a.*, s.state,
                  coalesce((SELECT string_agg(x.name, ', ' ORDER BY y.sequence) FROM studio_automation_action y
                              JOIN studio_action x ON x.id=y.action_id WHERE y.automation_id=a.id), '') AS acoes
                  FROM studio_automation a LEFT JOIN mooduo_module_state s ON s.name=a.module
                 ORDER BY a.model, a.sequence, a.created_at""")
    filtros = [(f"gat_{k}", "Gatilho", rot, (lambda r, k=k: r["trigger"] == k)) for k, rot in AU.TRIGGERS.items()]
    filtros += [("ativas", "Situação", "Ativas", lambda r: r["active"]),
                ("inativas", "Situação", "Desativadas", lambda r: not r["active"])]
    grupos = [("modelo", "Modelo", lambda r: r["model"]), ("gatilho", "Gatilho", lambda r: AU.TRIGGERS.get(r["trigger"])),
              ("modulo", "Módulo", lambda r: r["module"])]
    busca = Busca(request, rows, textos=lambda r: f"{r['name']} {r['model']} {r['acoes']} {r['module']}",
                  filtros=filtros, grupos=grupos)

    def linha(a):
        return {"href": f"/studio/automacoes/{a['id']}", "muted": a["state"] != "installed" or not a["active"],
                "cells": [a["name"], a["model"], AU.TRIGGERS.get(a["trigger"], a["trigger"]), a["acoes"], a["module"],
                          _sim_nao(a["active"])]}
    cols = [{"label": "Nome da regra"}, {"label": "Modelo"}, {"label": "Gatilho"}, {"label": "Ações"},
            {"label": "Módulo"}, {"label": "Ativa"}]
    return _lista(request, ctx, title="Regras de automação", base_url="/studio/automacoes",
                  new_url="/studio/automacoes/nova", columns=cols, busca=busca, linha=linha,
                  empty_title="Nenhuma regra de automação ainda.",
                  empty_text="Uma regra roda ações do servidor sozinha ao criar, alterar ou arquivar um registro, ou quando uma data chega.")


@router.get("/studio/automacoes/nova", response_class=HTMLResponse)
@router.post("/studio/automacoes/nova", response_class=HTMLResponse)
async def regra_nova(request: Request):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    with db.init_pool().connection() as conn:
        if not _all_actions(conn):
            toast(request, "error", "Crie uma ação do servidor antes de criar a regra.")
            return RedirectResponse("/studio/acoes/nova", status_code=303)
        defaults = {"model": request.query_params.get("model") or "core.produto", "trigger": "ao_criar", "active": False,
                    "module": "", "action_ids": [], "domain": [], "pre_domain": [],
                    "trigger_fields": [], "delay_number": 0, "delay_unit": "dias", "delay_direction": "depois"}

        def build(values):
            f = _ficha_regra(conn, values)
            f.action, f.crumbs = "/studio/automacoes/nova", [("Regras de automação", "/studio/automacoes"), ("Nova", None)]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_regra(request, ctx))


@router.get("/studio/automacoes/{rid:uuid}", response_class=HTMLResponse)
@router.post("/studio/automacoes/{rid:uuid}", response_class=HTMLResponse)
async def regra_editar(request: Request, rid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    S = _S()
    with db.init_pool().connection() as conn:
        rows = S._rows(conn, "SELECT * FROM studio_automation WHERE id=%s", (rid,))
        if not rows:
            toast(request, "error", "Regra não encontrada.")
            return RedirectResponse("/studio/automacoes", status_code=303)
        a = rows[0]
        acoes_ids = [str(r[0]) for r in conn.execute(
            "SELECT action_id FROM studio_automation_action WHERE automation_id=%s ORDER BY sequence", (rid,))]
        defaults = {"name": a["name"], "module": a["module"], "model": a["model"], "trigger": a["trigger"],
                    "active": a["active"], "action_ids": acoes_ids, "domain": domain_rows(a["domain"]),
                    "pre_domain": domain_rows(a["pre_domain"]), "trigger_fields": list(a["trigger_fields"] or []),
                    "time_field": a["time_field"], "delay_number": a["delay_number"], "delay_unit": a["delay_unit"],
                    "delay_direction": a["delay_direction"]}

        def build(values):
            f = _ficha_regra(conn, values, rid)
            f.action = f"/studio/automacoes/{rid}"
            f.crumbs = [("Regras de automação", "/studio/automacoes"), (a["name"], None)]
            f.buttons = [("Remover", f"/studio/automacoes/{rid}/remover", "Esta regra deixa de existir. As ações continuam.", True)]
            return f
        return await _tela(request, ctx, build, defaults, _salvar_regra(request, ctx, rid))


@router.post("/studio/automacoes/{rid:uuid}/remover")
def regra_remover(request: Request, rid: uuid.UUID):
    try:
        ctx = admin_ctx(request)
    except NotAdmin:
        return _deny()
    try:
        with env_of(ctx) as env:
            _AU().delete_automation(env, rid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(f"/studio/automacoes/{rid}", status_code=303)
    toast(request, "success", "Regra removida.")
    return RedirectResponse("/studio/automacoes", status_code=303)
