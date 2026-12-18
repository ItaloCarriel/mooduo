"""mooduo_studio — personalização técnica pela tela (no estilo do Odoo Studio).

* **Módulos definidos por dados**: o manifesto fica em ``studio_module`` e pode ser
  exportado como ``mooduo_module.yaml``. Instalar/desinstalar usa a mesma tabela de
  estados dos módulos em arquivo (``mooduo_module_state``).
* **Modelos e campos** (``ir.model``/``ir.model.fields``): cada mudança gera SQL de
  verdade (CREATE TABLE/ALTER TABLE), executado na transação e registrado em
  ``studio_migration`` com a volta (``down``). Modelos novos têm ``company_id`` e
  RLS FORCE como os do núcleo, e publicam eventos na outbox.
* **Campos calculados** rodam no avaliador seguro (``mooduo.orm.safe_eval``).

Tudo exige administrador e fica registrado em ``studio_audit``.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import yaml
from psycopg import sql
from psycopg.types.json import Jsonb

from mooduo.modules.manifest import CORE, Manifest
from mooduo.orm import AccessError, Model, fields as F, registry
from mooduo.orm.registry import env_open_hooks
from mooduo.orm.safe_eval import SandboxError, validate as validate_code
from mooduo.uuid7 import uuid7

MODULE_RE = re.compile(r"^mooduo_x_[a-z0-9_]{2,40}$")
MODEL_RE = re.compile(r"^x_[a-z][a-z0-9_]{1,40}$")
FIELD_RE = re.compile(r"^x_[a-z][a-z0-9_]{0,50}$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Rótulos simples para a tela (o "ttype" do Odoo).
FIELD_TYPES: dict[str, str] = {
    "char": "Texto curto", "text": "Texto longo", "html": "Texto formatado",
    "integer": "Número inteiro", "float": "Número decimal", "monetary": "Valor em R$",
    "boolean": "Sim ou não", "date": "Data", "datetime": "Data e hora",
    "selection": "Lista de opções", "many2one": "Ligação com um cadastro",
    "one2many": "Lista de registros ligados", "many2many": "Ligação com vários cadastros",
    "binary": "Arquivo",
}
SQL_TYPES = {"char": "text", "text": "text", "html": "text", "selection": "text", "integer": "bigint",
             "float": "double precision", "monetary": "numeric(14,2)", "boolean": "boolean", "date": "date",
             "datetime": "timestamptz", "many2one": "uuid", "binary": "bytea"}
FIELD_CLASS = {"char": F.Char, "text": F.Text, "html": F.Html, "integer": F.Integer, "float": F.Float,
               "monetary": F.Monetary, "boolean": F.Boolean, "date": F.Date, "datetime": F.Datetime,
               "binary": F.Binary}
SCOPES = {"empresa": "Só da empresa que cadastrou", "compartilhavel": "Pode ser compartilhado entre empresas"}
ICONS = ["layers", "archive", "users", "building", "clock", "mail", "phone", "send", "history", "settings",
         "kanban", "list", "check", "upload"]
COLORS = ["#0B6B57", "#2F5BD3", "#0D7F86", "#C46A00", "#C2410C", "#5145B8", "#14703F", "#3F4A5A", "#B4235A"]
# Modelos do núcleo que aceitam campos novos (cadastros). Os internos ficam de fora.
BASE_MODELS = {"core.produto": "mooduo_core", "core.parceiro": "mooduo_core"}
LINKABLE_BASE = {"core.produto", "core.parceiro", "core.company"}

_state: dict[str, Any] = {"gen": None, "models": set(), "attached": {}, "listeners": []}


class StudioError(ValueError):
    """Erro de validação com mensagem para o usuário."""


# --------------------------------------------------------------------------- utilidades
def require_admin(env) -> None:
    from mooduo.addons.mooduo_core.models import is_developer

    if not is_developer(env):
        raise AccessError("Só desenvolvedores podem usar o Studio.")


def audit(env, action: str, target: str, detail: dict | None = None) -> None:
    name = None
    if env.user_id:
        row = env.conn.execute("SELECT nome FROM core_user WHERE id=%s", (env.user_id,)).fetchone()
        name = row[0] if row else None
    env.conn.execute(
        "INSERT INTO studio_audit (user_id, user_name, action, target, detail) VALUES (%s,%s,%s,%s,%s)",
        (env.user_id, name or "Sistema", action, target, Jsonb(json.loads(json.dumps(detail or {}, default=str)))),
    )


def slug(text: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", t)).strip("_")


def _bump(conn) -> None:
    conn.execute("UPDATE studio_generation SET n = n + 1")
    _state["gen"] = None  # recarrega na próxima transação, mesmo se esta for desfeita


def _ddl(env, module: str, description: str, up: sql.Composable, down: sql.Composable | str = "") -> None:
    """Executa uma mudança de esquema e registra como migração do módulo."""
    conn = env.conn
    up_s = up.as_string(conn) if not isinstance(up, str) else up
    down_s = down.as_string(conn) if not isinstance(down, str) else down
    conn.execute(up_s)
    conn.execute("INSERT INTO studio_migration (module, description, up_sql, down_sql) VALUES (%s,%s,%s,%s)",
                 (module, description, up_s, down_s))


def _down(env, module: str, description: str, stmt: str) -> None:
    env.conn.execute(stmt)
    env.conn.execute("INSERT INTO studio_migration (module, description, up_sql, direction) VALUES (%s,%s,%s,'down')",
                     (module, description, stmt))


def _rows(conn, q: str, params=()) -> list[dict]:
    from psycopg.rows import dict_row

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(q, params)
        return cur.fetchall()


def installed_set(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}


def data_modules(conn) -> list[dict]:
    st = {r[0]: r[1] for r in conn.execute("SELECT name, state FROM mooduo_module_state")}
    out = _rows(conn, "SELECT * FROM studio_module ORDER BY created_at")
    for m in out:
        m["state"] = st.get(m["name"], "uninstalled")
    return out


def data_manifests(conn) -> dict[str, Manifest]:
    out = {}
    for m in data_modules(conn):
        out[m["name"]] = Manifest.from_dict({
            "name": m["name"], "version": m["version"], "license": "Proprietary", "author": "Studio",
            "runtime": "both", "depends": list(m["depends"] or []), "display_name": m["display_name"],
            "summary": m["summary"], "category": "Personalizado", "application": m["application"],
        })
    return out


def _closure(conn, module: str) -> set[str]:
    """O módulo e tudo de que ele depende (arquivo ou dados)."""
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    mans = {**load_manifests(settings.addons_path), **data_manifests(conn)}
    out, stack = set(), [module]
    while stack:
        n = stack.pop()
        if n in out or n not in mans:
            continue
        out.add(n)
        stack.extend(mans[n].depends)
    return out


def model_owner(conn, model: str) -> str | None:
    if model in BASE_MODELS:
        return BASE_MODELS[model]
    row = conn.execute("SELECT module FROM studio_model WHERE model=%s", (model,)).fetchone()
    return row[0] if row else None


def _module_row(conn, name: str) -> dict:
    rows = _rows(conn, "SELECT * FROM studio_module WHERE name=%s", (name,))
    if not rows:
        raise StudioError("Módulo não encontrado.")
    return rows[0]


def _need_installed(conn, module: str) -> None:
    if module not in installed_set(conn):
        raise StudioError("Instale o módulo antes de mudar o que ele tem.")


# --------------------------------------------------------------------------- carga no registro
def _make_field(r: dict) -> F.Field:
    kw = dict(string=r["label"], required=r["required"], readonly=r["readonly"], index=r["indexed"],
              help=r["help"] or "", custom=True, company_dependent=r["company_dependent"])
    if r["related"]:
        kw["related"] = r["related"]
        kw["store"] = r["store"]
    elif r["compute"]:
        kw["compute"] = r["compute"]
        kw["depends"] = list(r["depends"] or [])
        kw["store"] = r["store"]
    t = r["ttype"]
    if t == "selection":
        fld = F.Selection([tuple(x) for x in r["selection"]], **kw)
    elif t == "many2one":
        target = registry.get(r["relation"])
        fld = F.Many2one(r["relation"], check_company=bool(target._company_scoped or target._company_shareable), **kw)
    elif t == "one2many":
        kw.pop("company_dependent")
        fld = F.One2many(r["relation"], r["inverse"], **kw)
    elif t == "many2many":
        fld = F.Many2many(r["relation"], rel_table(r["model"], r["name"]), **kw)
    else:
        fld = FIELD_CLASS[t](**kw)
    if r["default_value"] is not None:
        fld.default = fld.convert(r["default_value"])
    return fld


def rel_table(model: str, field: str) -> str:
    return ("x_rel_" + model.replace(".", "_") + "_" + field)[:63]


def _make_model(r: dict) -> type:
    empresa = r["scope"] == "empresa"
    attrs: dict[str, Any] = {
        "__module__": __name__, "_name": r["model"], "_table": r["model"], "_description": r["label"],
        "_order": "x_name", "_rec_name": "x_name", "_company_scoped": empresa,
        "_company_shareable": not empresa, "_sync_columns": True, "_sync_publish": True,
        "_mensagens": bool(r.get("chatter")),          # thread de mensagens (chatter) ligada em Studio › Modelos
        "company_id": F.Many2one("core.company", "Empresa", required=empresa),
        "x_name": F.Char("Nome", required=True),
        "origin_node_id": F.UUID(readonly=True), "version": F.Integer(readonly=True),
        "cloud_version": F.Integer(readonly=True), "hlc": F.Char(readonly=True),
        "sync_status": F.Char(readonly=True), "local_created_at": F.Datetime(readonly=True),
        "local_updated_at": F.Datetime(readonly=True), "cloud_synced_at": F.Datetime(readonly=True),
        "deleted_at": F.Datetime(readonly=True),
    }
    if not empresa:
        attrs["shared"] = F.Boolean("Compartilhado", generated=True)
    return type("X_" + r["model"], (Model,), attrs)


def load(conn) -> None:
    """Sincroniza o registro de modelos deste processo com os metadados do banco."""
    installed = installed_set(conn)
    models = [m for m in _rows(conn, "SELECT * FROM studio_model ORDER BY sequence, created_at") if m["module"] in installed]
    want = {m["model"] for m in models}
    for name in list(_state["models"]):
        if name not in want:
            registry.pop(name, None)
            _state["models"].discard(name)
            _state["attached"].pop(name, None)
    for m in models:
        registry[m["model"]] = _make_model(m)  # classe nova: campos sempre do zero
        _state["models"].add(m["model"])
        _state["attached"][m["model"]] = set()
    for model, names in list(_state["attached"].items()):
        cls = registry.get(model) if model in registry else None
        for n in names:
            if cls is not None:
                cls._remove_field(n)
        _state["attached"][model] = set()
    rows = [r for r in _rows(conn, "SELECT * FROM studio_field ORDER BY sequence, created_at") if r["module"] in installed]
    for r in rows:
        if r["model"] not in registry:
            continue
        try:
            fld = _make_field(r)
        except KeyError:
            continue
        registry.get(r["model"])._add_field(r["name"], fld)
        _state["attached"].setdefault(r["model"], set()).add(r["name"])
    _apply_overrides(conn)
    _apply_orders(conn)
    _state["gen"] = conn.execute("SELECT n FROM studio_generation").fetchone()[0]
    for fn in _state["listeners"]:
        fn()


def _apply_overrides(conn) -> None:
    """Ajustes próprios dos campos de base (Configurações › Técnico › Campos): rótulo, ajuda, obrigatório,
    somente leitura e lista de opções. O campo do código é guardado e volta ao que era quando o ajuste some."""
    orig = _state.setdefault("orig", {})
    for (model, name), o in list(orig.items()):
        cls = registry.get(model) if model in registry else None
        if cls is None:
            continue
        if cls._fields.get(name) is not o["obj"]:
            cls._add_field(name, o["obj"])      # tinha virado "seleção": volta ao campo do código
        fld = o["obj"]
        fld.string, fld.help, fld.required, fld.readonly = o["string"], o["help"], o["required"], o["readonly"]
        if o.get("selection") is not None:
            fld.selection = o["selection"]
    orig.clear()
    if conn.execute("SELECT to_regclass('studio_field_override')").fetchone()[0] is None:
        return
    for r in _rows(conn, "SELECT model, name, label, help, required, readonly, selection FROM studio_field_override"):
        cls = registry.get(r["model"]) if r["model"] in registry else None
        fld = cls._fields.get(r["name"]) if cls is not None else None
        if fld is None or getattr(fld, "custom", False):
            continue
        orig[(r["model"], r["name"])] = {
            "obj": fld, "string": fld.string, "help": fld.help, "required": fld.required, "readonly": fld.readonly,
            "selection": list(fld.selection) if isinstance(fld, F.Selection) else None}
        if r["label"]:
            fld.string = r["label"]
        if r["help"] is not None:
            fld.help = r["help"]
        if r["required"] is not None:
            fld.required = bool(r["required"])
        if r["readonly"] is not None:
            fld.readonly = bool(r["readonly"])
        if r["selection"]:
            opts = [tuple(x) for x in r["selection"]]
            if isinstance(fld, F.Selection):
                fld.selection = opts
            elif type(fld) is F.Char:               # texto curto vira lista de opções
                novo = F.Selection(opts, fld.string, required=fld.required, default=fld.default, readonly=fld.readonly,
                                   index=fld.index, help=fld.help, company_dependent=fld.company_dependent)
                cls._add_field(r["name"], novo)


def _apply_orders(conn) -> None:
    """Ordenação padrão das listas por modelo (Configurações › Técnico › Modelos). O `_order` do código é guardado
    e volta quando o ajuste some."""
    orig = _state.setdefault("orig_order", {})
    for model, ordem in list(orig.items()):
        cls = registry.get(model) if model in registry else None
        if cls is not None:
            cls._order = ordem
    orig.clear()
    if conn.execute("SELECT to_regclass('studio_model_order')").fetchone()[0] is None:
        return
    for r in _rows(conn, "SELECT model, ordem FROM studio_model_order"):
        cls = registry.get(r["model"]) if r["model"] in registry else None
        if cls is None:
            continue
        nomes = [c.split()[0] for c in r["ordem"].split(",") if c.split()]
        if not nomes or any(n not in cls._fields for n in nomes):      # campo que sumiu: fica a ordem do código
            continue
        orig[r["model"]] = cls._order
        cls._order = r["ordem"]


def ensure_loaded(conn) -> None:
    try:
        n = conn.execute("SELECT n FROM studio_generation").fetchone()[0]
    except Exception:  # noqa: BLE001 — banco ainda sem o Studio
        return
    if n != _state["gen"]:
        load(conn)


def on_reload(fn) -> None:
    _state["listeners"].append(fn)


if ensure_loaded not in env_open_hooks:
    env_open_hooks.append(ensure_loaded)


# --------------------------------------------------------------------------- módulos
def create_module(env, *, name: str, display_name: str, summary: str = "", icon: str = "layers",
                  color: str = "#0B6B57", depends: list[str] | None = None, install: bool = True) -> str:
    require_admin(env)
    conn = env.conn
    display_name = (display_name or "").strip()
    if not display_name:
        raise StudioError("Dê um nome ao módulo.")
    name = (name or "").strip() or "mooduo_x_" + slug(display_name)
    if not name.startswith("mooduo_x_"):
        name = "mooduo_x_" + slug(name)
    if not MODULE_RE.match(name):
        raise StudioError("Nome técnico inválido: use mooduo_x_ seguido de letras minúsculas, números ou _.")
    if conn.execute("SELECT 1 FROM studio_module WHERE name=%s", (name,)).fetchone():
        raise StudioError(f"Já existe um módulo chamado {name}.")
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    known = {**load_manifests(settings.addons_path), **data_manifests(conn)}
    depends = [d for d in (depends or []) if d]
    missing = [d for d in depends if d not in known]
    if missing:
        raise StudioError(f"Dependência desconhecida: {', '.join(missing)}.")
    if icon not in ICONS:
        icon = "layers"
    if not COLOR_RE.match(color or ""):
        raise StudioError("Cor inválida: use o formato #RRGGBB.")
    conn.execute(
        """INSERT INTO studio_module (name, display_name, summary, icon, color, depends, created_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (name, display_name, summary.strip(), icon, color, Jsonb(depends), env.user_id))
    conn.execute(
        """INSERT INTO mooduo_module_state (name, version, state, depends, runtime)
           VALUES (%s,'1.0.0','uninstalled',%s,'both')
           ON CONFLICT (name) DO UPDATE SET state='uninstalled', depends=EXCLUDED.depends, updated_at=now()""",
        (name, Jsonb([CORE, *[d for d in depends if d != CORE]])))
    audit(env, "módulo criado", name, {"nome": display_name, "depende_de": depends})
    if install:
        install_module(env, name)
    else:
        _bump(conn)
    return name


def save_view_override(env, xml_id: str, arch: str) -> None:
    """Edita diretamente uma visão de arquivo: a nova arquitetura fica no Studio e vale no lugar da original."""
    from mooduo import views as V

    require_admin(env)
    conn = env.conn
    base = next((v for v in V.file_views(_addons_path()) if v.xml_id == xml_id), None)
    if base is None:
        raise StudioError("Só visões de arquivo de módulo têm edição direta.")
    if base.module not in installed_set(conn):
        raise StudioError("O módulo desta visão não está instalado.")
    V.validate_view(conn, model=base.model, vtype=base.vtype, arch=arch, inherit=base.inherit, xml_id=xml_id,
                    module=base.module, priority=base.priority)
    conn.execute("""INSERT INTO studio_view_override (xml_id, arch, updated_by) VALUES (%s,%s,%s)
                    ON CONFLICT (xml_id) DO UPDATE SET arch=EXCLUDED.arch, updated_at=now(), updated_by=EXCLUDED.updated_by""",
                 (xml_id, arch, env.user_id))
    audit(env, "visão editada", xml_id, {"modelo": base.model, "tipo": base.vtype, "origem": "arquivo"})
    _bump(conn)


def restore_view_override(env, xml_id: str) -> None:
    """Volta a visão de arquivo ao original (apaga a edição direta)."""
    require_admin(env)
    n = env.conn.execute("DELETE FROM studio_view_override WHERE xml_id=%s", (xml_id,)).rowcount
    if not n:
        raise StudioError("Esta visão não foi editada: já está como no arquivo do módulo.")
    audit(env, "visão restaurada", xml_id)
    _bump(env.conn)


def _addons_path():
    from mooduo.config import settings

    return settings.addons_path


DEFAULT_MODULE = "mooduo_x_personalizacoes"


def ensure_default_module(env, model: str | None = None) -> str:
    """Módulo padrão "Personalizações" (como o ``studio_customization`` do Odoo): ações, regras e ações
    programadas não exigem escolher módulo. É criado na primeira vez e passa a depender do módulo dono do
    modelo usado, se ainda não depender."""
    require_admin(env)
    conn = env.conn
    row = conn.execute("SELECT depends FROM studio_module WHERE name=%s", (DEFAULT_MODULE,)).fetchone()
    owner = model_owner(conn, model) if model else None
    owner = owner if owner and owner != CORE else None
    if row is None:
        return create_module(env, name=DEFAULT_MODULE, display_name="Personalizações",
                             summary="Ações, regras e ajustes criados pela tela, sem módulo próprio",
                             depends=[owner] if owner else [])
    depends = list(row[0] or [])
    if owner and owner not in _closure(conn, DEFAULT_MODULE):
        depends.append(owner)
        conn.execute("UPDATE studio_module SET depends=%s WHERE name=%s", (Jsonb(depends), DEFAULT_MODULE))
        conn.execute("UPDATE mooduo_module_state SET depends=%s, updated_at=now() WHERE name=%s",
                     (Jsonb([CORE, *[d for d in depends if d != CORE]]), DEFAULT_MODULE))
        _bump(conn)
    if DEFAULT_MODULE not in installed_set(conn):
        install_module(env, DEFAULT_MODULE)
    return DEFAULT_MODULE


def update_module(env, name: str, *, display_name: str, summary: str, icon: str, color: str) -> None:
    require_admin(env)
    _module_row(env.conn, name)
    if not display_name.strip():
        raise StudioError("Dê um nome ao módulo.")
    if not COLOR_RE.match(color or ""):
        raise StudioError("Cor inválida: use o formato #RRGGBB.")
    env.conn.execute("UPDATE studio_module SET display_name=%s, summary=%s, icon=%s, color=%s WHERE name=%s",
                     (display_name.strip(), summary.strip(), icon if icon in ICONS else "layers", color, name))
    audit(env, "módulo alterado", name, {"nome": display_name})
    _bump(env.conn)


def install_module(env, name: str) -> list[str]:
    """Instala (com as dependências de dados ainda não instaladas) e aplica o esquema."""
    require_admin(env)
    conn = env.conn
    mod = _module_row(conn, name)
    installed = installed_set(conn)
    if name in installed:
        return []
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    files = load_manifests(settings.addons_path)
    done = []
    for dep in mod["depends"] or []:
        if dep in files and dep not in installed:
            raise StudioError(f"Este módulo precisa de {files[dep].display_name or dep}, que não está instalado.")
        if dep not in files and dep not in installed:
            done += install_module(env, dep)
    conn.execute("UPDATE mooduo_module_state SET state='to install', updated_at=now() WHERE name=%s", (name,))
    for m in _rows(conn, "SELECT * FROM studio_model WHERE module=%s ORDER BY sequence, created_at", (name,)):
        _create_table(env, m)
    for f in _rows(conn, "SELECT * FROM studio_field WHERE module=%s ORDER BY sequence, created_at", (name,)):
        _add_column(env, f)
    conn.execute("UPDATE mooduo_module_state SET state='installed', installed_at=now(), updated_at=now() WHERE name=%s",
                 (name,))
    audit(env, "módulo instalado", name)
    _bump(conn)
    load(conn)
    _backfill(env, name)
    return done + [name]


def dependents(conn, name: str) -> list[str]:
    mans = data_manifests(conn)
    out, frontier = [], [name]
    while frontier:
        cur = frontier.pop()
        for m in mans.values():
            if cur in m.depends and m.name not in out:
                out.append(m.name)
                frontier.append(m.name)
    return out


def uninstall_module(env, name: str) -> list[str]:
    """Desinstala o módulo e quem depende dele. Apaga as colunas e tabelas criadas (dados somem)."""
    require_admin(env)
    conn = env.conn
    _module_row(conn, name)
    installed = installed_set(conn)
    chain = [d for d in reversed(dependents(conn, name)) if d in installed]
    if name in installed:
        chain.append(name)
    for mod in chain:
        conn.execute("UPDATE mooduo_module_state SET state='to remove', updated_at=now() WHERE name=%s", (mod,))
        for f in reversed(_rows(conn, "SELECT * FROM studio_field WHERE module=%s ORDER BY sequence, created_at", (mod,))):
            _drop_column(env, f)
        for m in reversed(_rows(conn, "SELECT * FROM studio_model WHERE module=%s ORDER BY sequence, created_at", (mod,))):
            _down(env, mod, f"remove a tabela {m['model']}",
                  sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(sql.Identifier(m["model"])).as_string(conn))
        conn.execute("UPDATE mooduo_module_state SET state='uninstalled', installed_at=NULL, updated_at=now() WHERE name=%s",
                     (mod,))
        audit(env, "módulo desinstalado", mod)
    _bump(conn)
    load(conn)
    return chain


def _export_automacoes(conn, name: str) -> dict:
    """Definicoes para revisao, sem estado operacional nem identidade de empresa."""
    def referencia(acao):
        return {k: acao[k] for k in ("module", "model", "name")}

    agenda = []
    for cron in _rows(conn, """SELECT c.name AS cron_name, c.interval_number, c.interval_type, c.priority,
                                      a.module, a.model, a.name
                                 FROM studio_cron c JOIN studio_action a ON a.id=c.action_id
                                WHERE c.module=%s ORDER BY c.priority, c.name, c.id""", (name,)):
        agenda.append({"name": cron["cron_name"], "action": referencia(cron),
                       "interval_number": cron["interval_number"], "interval_type": cron["interval_type"],
                       "priority": cron["priority"], "active": False, "requires_company_selection": True})

    regras = _rows(conn, """SELECT id, name, model, trigger, trigger_fields, pre_domain, domain, time_field,
                                 delay_number, delay_unit, delay_direction, sequence
                            FROM studio_automation WHERE module=%s ORDER BY sequence, name, id""", (name,))
    por_id = {regra["id"]: [] for regra in regras}
    if por_id:
        for acao in _rows(conn, """SELECT x.automation_id, a.module, a.model, a.name
                                    FROM studio_automation_action x JOIN studio_action a ON a.id=x.action_id
                                   WHERE x.automation_id=ANY(%s) ORDER BY x.automation_id, x.sequence, x.action_id""",
                          (list(por_id),)):
            por_id[acao["automation_id"]].append(referencia(acao))
    return {
        "scheduled_actions": agenda,
        "automation_rules": [{**{k: v for k, v in regra.items() if k != "id"}, "active": False,
                              "actions": por_id[regra["id"]]} for regra in regras],
    }


def export_yaml(conn, name: str) -> str:
    """Manifesto completo do módulo (formato mooduo_module.yaml + seção studio)."""
    m = _module_row(conn, name)
    clean = lambda rows, drop: [{k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in r.items()  # noqa: E731
                                 if k not in drop and v not in (None, "", [], False) or k in ("store",)} for r in rows]
    data = {
        "name": m["name"], "display_name": m["display_name"], "version": m["version"], "license": "Proprietary",
        "author": "Studio (Mooduo)", "category": "Personalizado", "summary": m["summary"],
        "application": m["application"], "runtime": "both", "depends": list(m["depends"] or []),
        "studio": {
            "icon": m["icon"], "color": m["color"],
            "models": clean(_rows(conn, "SELECT model, label, description, scope, sequence FROM studio_model WHERE module=%s"
                                  " ORDER BY sequence, created_at", (name,)), set()),
            "fields": clean(_rows(conn, "SELECT model, name, ttype, label, help, required, readonly, indexed,"
                                  " default_value, company_dependent, selection, relation, inverse, related, compute,"
                                  " depends, store, sequence FROM studio_field WHERE module=%s ORDER BY sequence, created_at",
                                  (name,)), set()),
            "views": clean(_rows(conn, "SELECT xml_id, name, model, vtype AS type, inherit_xml_id AS inherit, priority, arch,"
                                 " active FROM studio_view WHERE module=%s ORDER BY created_at", (name,)), set()),
            "server_actions": clean(_rows(conn, "SELECT name, model, kind, target_model, assignments, code, binding,"
                                          " trigger, trigger_fields, domain, active FROM studio_action WHERE module=%s"
                                          " ORDER BY sequence, created_at", (name,)), set()),
            **_export_automacoes(conn, name),
            "migrations": [{"description": r["description"], "up": r["up_sql"], "down": r["down_sql"]}
                           for r in _rows(conn, "SELECT description, up_sql, down_sql FROM studio_migration"
                                          " WHERE module=%s AND direction='up' ORDER BY id", (name,))],
        },
    }
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110)


# --------------------------------------------------------------------------- modelos
def _create_table(env, m: dict) -> None:
    t = sql.Identifier(m["model"])
    empresa = m["scope"] == "empresa"
    up = sql.SQL("""CREATE TABLE {t} (
  id               uuid PRIMARY KEY,
  company_id       uuid {nn} REFERENCES core_company(id),
  {shared}x_name   text NOT NULL,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX {idx} ON {t} (company_id);
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
""").format(t=t, nn=sql.SQL("NOT NULL" if empresa else ""), idx=sql.Identifier(m["model"] + "_company"),
            shared=sql.SQL("" if empresa else "shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,\n  "))
    if empresa:
        pol = sql.SQL("""CREATE POLICY {p} ON {t}
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));""")
    else:
        pol = sql.SQL("""CREATE POLICY {p} ON {t}
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = {lit}
                    AND c.record_id = {t}.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));""")
    up = up + pol.format(p=sql.Identifier(m["model"] + "_empresa"), t=t, lit=sql.Literal(m["model"]))
    _ddl(env, m["module"], f"cria a tabela {m['model']}", up, sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(t))


def create_model(env, *, module: str, label: str, model: str = "", scope: str = "empresa",
                 description: str = "") -> str:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    label = (label or "").strip()
    if not label:
        raise StudioError("Dê um nome ao modelo (ex.: Veículo).")
    model = (model or "").strip() or "x_" + slug(label)
    if not model.startswith("x_"):
        model = "x_" + slug(model)
    if not MODEL_RE.match(model):
        raise StudioError("Nome técnico inválido: use x_ seguido de letras minúsculas, números ou _.")
    if model in registry or conn.execute("SELECT 1 FROM studio_model WHERE model=%s", (model,)).fetchone():
        raise StudioError(f"Já existe um modelo {model}.")
    if scope not in SCOPES:
        raise StudioError("Escolha se o cadastro é só da empresa ou compartilhável.")
    row = {"model": model, "module": module, "label": label, "description": description.strip(), "scope": scope}
    conn.execute("INSERT INTO studio_model (model, module, label, description, scope) VALUES (%s,%s,%s,%s,%s)",
                 (model, module, label, row["description"], scope))
    _create_table(env, row)
    audit(env, "modelo criado", model, {"módulo": module, "nome": label, "escopo": scope})
    _bump(conn)
    load(conn)
    return model


# --------------------------------------------------------------------------- opções do modelo (ficha do modelo)
OPCOES_MODELO = ("chatter", "atividades", "email", "lista_bloqueio_email")


def model_options(conn, model: str) -> dict | None:
    """Opções de um modelo criado no Studio (thread, atividades, e-mail, lista de bloqueio). ``None`` para os demais."""
    rows = _rows(conn, "SELECT model, label, " + ", ".join(OPCOES_MODELO) + " FROM studio_model WHERE model=%s", (model,))
    return rows[0] if rows else None


def sincronizar_chatter(conn, model: str, label: str, ligado: bool) -> None:
    """Liga/desliga o chatter do modelo no módulo Mensagens (``msg_modelo``, que o fio exige). Sem o módulo instalado,
    não faz nada: a opção fica gravada e vale quando ele for instalado (o acesso ao fio confere de novo)."""
    if conn.execute("SELECT to_regclass('msg_modelo')").fetchone()[0] is None:
        return
    conn.execute(
        """INSERT INTO msg_modelo (modelo, rotulo, ativo) VALUES (%s, %s, %s)
           ON CONFLICT (modelo) DO UPDATE SET ativo = EXCLUDED.ativo, rotulo = EXCLUDED.rotulo""",
        (model, label, bool(ligado)))


def set_model_options(env, model: str, *, chatter: bool = False, atividades: bool = False, email: bool = False,
                      lista_bloqueio_email: bool = False) -> dict:
    """Grava as opções da ficha de um modelo do Studio. Só administradores; os modelos do sistema não entram aqui."""
    require_admin(env)
    conn = env.conn
    row = model_options(conn, model)
    if row is None:
        raise StudioError("Só os modelos criados no Studio têm estas opções.")
    if atividades and not chatter:
        raise StudioError("Atividades ficam no chatter: marque também Thread de mensagens.")
    if lista_bloqueio_email and not email:
        raise StudioError("A lista de bloqueio é do e-mail: marque também E-mail.")
    novo = {"chatter": bool(chatter), "atividades": bool(atividades), "email": bool(email),
            "lista_bloqueio_email": bool(lista_bloqueio_email)}
    conn.execute("UPDATE studio_model SET chatter=%(chatter)s, atividades=%(atividades)s, email=%(email)s, "
                 "lista_bloqueio_email=%(lista_bloqueio_email)s WHERE model=%(model)s", {**novo, "model": model})
    sincronizar_chatter(conn, model, row["label"], novo["chatter"])
    audit(env, "opções alteradas", model, novo)
    _bump(conn)
    load(conn)
    return novo


def editable_models(conn) -> list[dict]:
    """Modelos que aceitam campos novos: cadastros do núcleo + modelos criados no Studio."""
    out = [{"model": m, "label": registry.get(m)._description, "module": mod, "custom": False}
           for m, mod in BASE_MODELS.items() if m in registry]
    inst = installed_set(conn)
    for r in _rows(conn, "SELECT model, label, module, scope FROM studio_model ORDER BY label"):
        out.append({"model": r["model"], "label": r["label"], "module": r["module"], "custom": True,
                    "scope": r["scope"], "installed": r["module"] in inst})
    return out


# --------------------------------------------------------------------------- campos
def _field_column(f: dict) -> str | None:
    if f["ttype"] in ("one2many", "many2many"):
        return None
    if (f["compute"] or f["related"]) and not f["store"]:
        return None
    return "jsonb" if f["company_dependent"] else SQL_TYPES[f["ttype"]]


def _table_of(model: str) -> str:
    return model if model.startswith("x_") else registry.get(model)._table


def _add_column(env, f: dict) -> None:
    table = sql.Identifier(_table_of(f["model"]))
    col = sql.Identifier(f["name"])
    coltype = _field_column(f)
    desc = f"{f['model']}.{f['name']}"
    if f["ttype"] == "many2many":
        rel = rel_table(f["model"], f["name"])
        up = sql.SQL("CREATE TABLE {r} (a uuid NOT NULL REFERENCES {t}(id) ON DELETE CASCADE, b uuid NOT NULL"
                     " REFERENCES {c}(id) ON DELETE CASCADE, PRIMARY KEY (a, b))").format(
            r=sql.Identifier(rel), t=table, c=sql.Identifier(_table_of(f["relation"])))
        _ddl(env, f["module"], f"cria a relação {desc}", up, sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(rel)))
        return
    if coltype is None:
        return
    parts = [sql.SQL("ALTER TABLE {} ADD COLUMN {} {}").format(table, col, sql.SQL(coltype))]
    if f["ttype"] == "many2one":
        parts.append(sql.SQL("REFERENCES {}(id)").format(sql.Identifier(_table_of(f["relation"]))))
    if f["default_value"] is not None and not f["company_dependent"] and not f["compute"] and not f["related"]:
        parts.append(sql.SQL("DEFAULT {}").format(sql.Literal(f["default_value"])))
    up = sql.SQL(" ").join(parts)
    if f["indexed"]:
        up = up + sql.SQL("; CREATE INDEX {} ON {} ({})").format(
            sql.Identifier((_table_of(f["model"]) + "_" + f["name"] + "_idx")[:63]), table, col)
    _ddl(env, f["module"], f"cria a coluna {desc}", up,
         sql.SQL("ALTER TABLE {} DROP COLUMN IF EXISTS {}").format(table, col))


def _drop_column(env, f: dict) -> None:
    conn = env.conn
    if conn.execute("SELECT to_regclass(%s)", (_table_of(f["model"]),)).fetchone()[0] is None:
        return
    if f["ttype"] == "many2many":
        stmt = sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(rel_table(f["model"], f["name"])))
    elif _field_column(f):
        stmt = sql.SQL("ALTER TABLE {} DROP COLUMN IF EXISTS {}").format(
            sql.Identifier(_table_of(f["model"])), sql.Identifier(f["name"]))
    else:
        return
    _down(env, f["module"], f"remove {f['model']}.{f['name']}", stmt.as_string(conn))


def _backfill(env, module: str | None = None, field_ids: list | None = None) -> None:
    """Preenche campos calculados guardados nos registros que este usuário vê."""
    q = "SELECT * FROM studio_field WHERE store AND (compute IS NOT NULL OR related IS NOT NULL)"
    params: list = []
    if module:
        q += " AND module=%s"
        params.append(module)
    if field_ids:
        q += " AND id = ANY(%s)"
        params.append(field_ids)
    for f in _rows(env.conn, q, params):
        if f["model"] not in registry:
            continue
        cls = registry.get(f["model"])
        fld = cls._fields.get(f["name"])
        if fld is None:
            continue
        recs = env[f["model"]].search(limit=100000)
        recs._store_computed([fld], recs._records)


def _resolve_path(model: str, path: str) -> F.Field:
    cur = registry.get(model)
    fld = None
    parts = path.split(".")
    for i, p in enumerate(parts):
        fld = cur._fields.get(p)
        if fld is None:
            raise StudioError(f"O caminho {path} não existe: {cur._description or cur._name} não tem {p}.")
        if i < len(parts) - 1:
            if not isinstance(fld, F.Many2one):
                raise StudioError(f"No caminho {path}, {p} precisa ser uma ligação com um cadastro.")
            cur = registry.get(fld.comodel)
    return fld


def _ttype_of(fld: F.Field) -> str:
    t = fld.ttype
    return {"numeric": "float", "uuid": "char", "json": "text"}.get(t, t)


def field_payload(conn, model: str, data: dict) -> dict:
    """Valida o que veio do assistente e devolve a linha para ``studio_field``."""
    if model not in registry:
        raise StudioError("Modelo não encontrado (o módulo dele está instalado?).")
    cls = registry.get(model)
    label = (data.get("label") or "").strip()
    if not label:
        raise StudioError("Dê um rótulo ao campo (ex.: Cor).")
    name = (data.get("name") or "").strip() or "x_" + slug(label)
    if not name.startswith("x_"):
        name = "x_" + slug(name)
    if not FIELD_RE.match(name):
        raise StudioError("Nome técnico inválido: use x_ seguido de letras minúsculas, números ou _.")
    if name in cls._fields:
        raise StudioError(f"{cls._description or model} já tem um campo {name}.")
    ttype = data.get("ttype") or "char"
    related = (data.get("related") or "").strip() or None
    compute = (data.get("compute") or "").strip() or None
    if related:
        target = _resolve_path(model, related)
        ttype = _ttype_of(target)
        if isinstance(target, F.Many2one):
            data["relation"] = target.comodel
        if isinstance(target, F.Selection):
            data["selection"] = list(target.selection)
    if ttype not in FIELD_TYPES:
        raise StudioError("Escolha um tipo de campo válido.")
    row: dict[str, Any] = {
        "model": model, "name": name, "ttype": ttype, "label": label, "help": (data.get("help") or "").strip(),
        "required": bool(data.get("required")), "readonly": bool(data.get("readonly")),
        "indexed": bool(data.get("indexed")), "company_dependent": bool(data.get("company_dependent")),
        "selection": [], "relation": None, "inverse": None, "related": related, "compute": None if related else compute,
        "depends": [], "store": bool(data.get("store", True)), "default_value": None,
    }
    if ttype == "selection":
        opts = data.get("selection") or []
        if isinstance(opts, str):
            opts = [ln.split(";", 1) if ";" in ln else [slug(ln) or ln, ln] for ln in opts.splitlines() if ln.strip()]
        opts = [[str(a).strip(), str(b).strip()] for a, b in opts]
        if not opts:
            raise StudioError("Liste as opções, uma por linha (ex.: azul;Azul).")
        if len({a for a, _ in opts}) != len(opts):
            raise StudioError("As opções precisam ter valores diferentes.")
        row["selection"] = opts
    if ttype in ("many2one", "one2many", "many2many"):
        rel = (data.get("relation") or "").strip()
        if rel not in registry or (rel not in LINKABLE_BASE and not rel.startswith("x_")):
            raise StudioError("Escolha com qual cadastro este campo se liga.")
        row["relation"] = rel
        if ttype == "one2many":
            inv = (data.get("inverse") or "").strip()
            invf = registry.get(rel)._fields.get(inv)
            if not isinstance(invf, F.Many2one) or invf.comodel != model:
                raise StudioError(f"Para a lista, escolha o campo de {registry.get(rel)._description} que aponta"
                                  f" para {cls._description or model}.")
            row["inverse"] = inv
            row["store"] = False
        if ttype == "many2many":
            row["store"] = False
    if ttype in ("one2many", "many2many", "binary") and row["company_dependent"]:
        raise StudioError("Este tipo de campo não pode ter um valor por empresa.")
    if (compute or related) and row["company_dependent"]:
        raise StudioError("Campo calculado não pode ter valor por empresa.")
    if compute and not related:
        try:
            validate_code(compute, "eval")
        except SandboxError as e:
            raise StudioError(f"Cálculo inválido: {e}.") from None
        deps = data.get("depends") or []
        if isinstance(deps, str):
            deps = [d.strip() for d in re.split(r"[,\s]+", deps) if d.strip()]
        for d in deps:
            _resolve_path(model, d)
        row["depends"] = deps
        row["readonly"] = True
    if related:
        row["depends"] = [related]
        row["readonly"] = True
        if "store" not in data:
            row["store"] = False
    if not (compute or related) and ttype not in ("one2many", "many2many"):
        row["store"] = True
    dv = data.get("default")
    if dv not in (None, "") and not (compute or related) and ttype not in ("one2many", "many2many", "binary", "many2one"):
        probe = FIELD_CLASS.get(ttype, F.Char)(string=label) if ttype != "selection" else F.Selection(row["selection"], label)
        if ttype == "boolean":
            dv = str(dv).lower() in ("1", "true", "sim", "on", "yes")
        try:
            v = probe.convert(str(dv).replace(",", ".") if ttype in ("float", "monetary", "integer") else dv)
        except ValueError as e:
            raise StudioError(f"Valor padrão: {e}") from None
        row["default_value"] = json.loads(json.dumps(v, default=str))
    return row


def add_field(env, *, module: str, model: str, **data) -> uuid.UUID:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    owner = model_owner(conn, model)
    if owner is None:
        raise StudioError("Este modelo não aceita campos novos.")
    if owner not in _closure(conn, module):
        raise StudioError(f"O módulo precisa depender de {owner} para mudar {model}.")
    row = field_payload(conn, model, data)
    if row["relation"] and row["relation"].startswith("x_"):
        rel_owner = model_owner(conn, row["relation"])
        if rel_owner not in _closure(conn, module):
            raise StudioError(f"O módulo precisa depender de {rel_owner} para ligar com {row['relation']}.")
    fid = uuid7()
    seq = conn.execute("SELECT coalesce(max(sequence), 90) + 10 FROM studio_field WHERE model=%s", (model,)).fetchone()[0]
    conn.execute(
        """INSERT INTO studio_field (id, module, model, name, ttype, label, help, required, readonly, indexed,
             default_value, company_dependent, selection, relation, inverse, related, compute, depends, store, sequence)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (fid, module, model, row["name"], row["ttype"], row["label"], row["help"], row["required"], row["readonly"],
         row["indexed"], Jsonb(row["default_value"]) if row["default_value"] is not None else None,
         row["company_dependent"], Jsonb(row["selection"]), row["relation"], row["inverse"], row["related"],
         row["compute"], Jsonb(row["depends"]), row["store"], seq))
    _add_column(env, {**row, "module": module})
    audit(env, "campo criado", f"{model}.{row['name']}", {"módulo": module, "tipo": row["ttype"], "rótulo": row["label"],
                                                         "cálculo": row["compute"], "relacionado": row["related"]})
    _bump(conn)
    load(conn)
    if row["store"] and (row["compute"] or row["related"]):
        _backfill(env, field_ids=[fid])
    return fid


def field_usage(conn, f: dict) -> list[str]:
    """Onde o campo é usado (impede remover e quebrar outra coisa)."""
    used = []
    for o in _rows(conn, "SELECT model, name, depends, related FROM studio_field WHERE id <> %s", (f["id"],)):
        paths = list(o["depends"] or []) + ([o["related"]] if o["related"] else [])
        if o["model"] == f["model"] and any(p.split(".")[0] == f["name"] for p in paths):
            used.append(f"campo {o['name']}")
    pat = re.compile(r"""name=["']%s["']""" % re.escape(f["name"]))
    for v in _rows(conn, "SELECT name, model, arch FROM studio_view WHERE active"):
        if pat.search(v["arch"]) and (v["model"] == f["model"]):
            used.append(f"visão {v['name']}")
    for a in _rows(conn, "SELECT name, model, assignments, code, domain FROM studio_action"):
        blob = json.dumps(a["assignments"]) + (a["code"] or "") + json.dumps(a["domain"])
        if a["model"] == f["model"] and f["name"] in blob:
            used.append(f"ação {a['name']}")
    return used


def remove_field(env, field_id) -> None:
    require_admin(env)
    conn = env.conn
    rows = _rows(conn, "SELECT * FROM studio_field WHERE id=%s", (field_id,))
    if not rows:
        raise StudioError("Campo não encontrado.")
    f = rows[0]
    used = field_usage(conn, f)
    if used:
        raise StudioError("Não dá para remover: o campo é usado em " + ", ".join(used) + ".")
    if f["module"] in installed_set(conn):
        _drop_column(env, f)
    conn.execute("DELETE FROM studio_field WHERE id=%s", (field_id,))
    audit(env, "campo removido", f"{f['model']}.{f['name']}", {"módulo": f["module"]})
    _bump(conn)
    load(conn)


def fields_of(conn, model: str) -> list[dict]:
    """Campos de um modelo para as telas do Studio (do código e criados aqui)."""
    cls = registry.get(model)
    custom = {r["name"]: r for r in _rows(conn, "SELECT * FROM studio_field WHERE model=%s", (model,))}
    hidden = {"origin_node_id", "version", "cloud_version", "hlc", "local_created_at", "cloud_synced_at", "deleted_at",
              "password_hash", "consentimento_lgpd"}
    out = []
    for name, f in cls._fields.items():
        if name in hidden:
            continue
        c = custom.get(name)
        out.append({"name": name, "label": f.string, "ttype": _ttype_of(f), "type_label": FIELD_TYPES.get(_ttype_of(f), f.ttype),
                    "custom": c is not None, "id": c["id"] if c else None, "module": c["module"] if c else None,
                    "required": f.required, "readonly": f.readonly, "compute": c["compute"] if c else None,
                    "related": f.related, "store": f.store, "company_dependent": f.company_dependent,
                    "relation": getattr(f, "comodel", None), "help": f.help})
    return out
