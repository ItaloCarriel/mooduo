"""Configurações › Técnico (no estilo de Configurações › Técnico › Modelos do Odoo).

Registro de *todos* os modelos do processo (núcleo, configurações, catálogo e os
criados no Studio) com seus campos, direitos de acesso, regras de registro e
visões. As mudanças reaproveitam o Studio (``add_field``/``remove_field``/
``create_model``); aqui ficam só o que faltava:

* ``update_field`` — editar um campo personalizado (rótulo, ajuda, obrigatório,
  somente leitura, indexado, cálculo);
* ``set_field_override`` — rótulo/ajuda próprios de um campo de base (o código
  não muda; a tela mostra o texto salvo);
* ``create_menu`` — "Criar um menu": mostra o modelo personalizado na grade de apps.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from psycopg import sql

from mooduo.orm import fields as F, registry
from mooduo.orm.safe_eval import SandboxError, validate as validate_code

from . import models as S

BASE, CUSTOM = "base", "personalizado"
KIND_LABEL = {BASE: "Objeto de base", CUSTOM: "Objeto personalizado"}
GROUPS = [("usuario", "Usuário interno"), ("admin", "Administrador")]
# Direitos que o código impõe (ganchos que exigem administrador). (ler, alterar, criar, excluir)
_ADMIN_ONLY = (True, False, False, False)
RIGHTS_CODE: dict[str, dict[str, tuple]] = {
    "core.company": {"usuario": _ADMIN_ONLY},
    "core.user": {"usuario": (False, False, False, False)},
    "core.group": {"usuario": _ADMIN_ONLY},
    "settings.value": {"usuario": _ADMIN_ONLY},
    "sync.outbox": {"usuario": _ADMIN_ONLY, "admin": _ADMIN_ONLY},
}
_HIDDEN_FIELDS = {"password_hash"}
_TECH_FIELDS = {"origin_node_id", "version", "cloud_version", "hlc", "sync_status", "local_created_at",
                "local_updated_at", "cloud_synced_at", "deleted_at"}
COMPUTE_HELP = (
    "Como definir um campo calculado: escreva uma expressão que devolve o valor. "
    "Use record para o registro (ex.: record.preco_venda * 0.9 ou "
    "record.x_largura * record.x_altura). Liste em Dependências os campos usados, "
    "separados por vírgula, para o valor ser recalculado quando eles mudarem."
)


def module_of(cls) -> str:
    mod = getattr(cls, "__module__", "") or ""
    m = re.match(r"mooduo\.addons\.([a-z0-9_]+)", mod)
    return m.group(1) if m else ""


# --------------------------------------------------------------------------- modelos
def all_models(conn) -> list[dict]:
    """Todos os modelos do registro, em ordem de nome técnico, com um ID estável na lista."""
    custom = {r["model"]: r for r in S._rows(conn, "SELECT model, module, label, scope FROM studio_model")}
    out = []
    for i, name in enumerate(sorted(registry.keys()), start=1):
        cls = registry.get(name)
        c = custom.get(name)
        out.append({
            "id": i, "model": name, "label": (c["label"] if c else cls._description) or name,
            "kind": CUSTOM if c else BASE, "kind_label": KIND_LABEL[CUSTOM if c else BASE],
            "module": c["module"] if c else module_of(cls), "order": cls._order, "table": _table(cls, name),
            "order_base": S._state.get("orig_order", {}).get(name, cls._order),
            "order_custom": name in S._state.get("orig_order", {}),
            "n_fields": sum(1 for n in cls._fields if n not in _HIDDEN_FIELDS),
            "accepts_fields": S.model_owner(conn, name) is not None,
        })
    return out


# --------------------------------------------------------------------------- ordenação das listas
ORDEM_ROTULOS = {"id": "ID (ordem de criação)", "local_created_at": "Data de criação",
                 "local_updated_at": "Última alteração"}
_ORDEM_FORA = {"one2many", "many2many", "json", "binary", "text", "many2one"}


def order_options(cls) -> list[tuple[str, str]]:
    """Campos pelos quais a lista pode ser ordenada: guardados no banco e comparáveis (sem relações nem arquivos)."""
    out = []
    for name, f in cls._fields.items():
        if name in _HIDDEN_FIELDS or name == "shared" or not f.column or f.ttype in _ORDEM_FORA:
            continue
        out.append((name, ORDEM_ROTULOS.get(name) or f.string or name))
    primeiros = [n for n in ("local_created_at", "local_updated_at", "id") if any(o[0] == n for o in out)]
    resto = sorted((o for o in out if o[0] not in primeiros), key=lambda o: o[1].lower())
    return [(n, ORDEM_ROTULOS[n]) for n in primeiros] + resto


def order_parts(ordem: str) -> list[tuple[str, str]]:
    """'nome, data desc' -> [('nome', 'asc'), ('data', 'desc')]."""
    out = []
    for chunk in (ordem or "").split(","):
        bits = chunk.split()
        if bits:
            out.append((bits[0], "desc" if len(bits) > 1 and bits[1].lower() == "desc" else "asc"))
    return out


def normalize_order(cls, partes: list[tuple[str, str]]) -> str:
    """Valida até duas chaves (campo e direção) e devolve o texto do `_order`."""
    validos = {n for n, _l in order_options(cls)}
    chaves = []
    for campo, direcao in partes:
        campo = (campo or "").strip()
        if not campo:
            continue
        if campo not in validos:
            raise S.StudioError(f"Não dá para ordenar por «{campo}»: escolha um campo da lista.")
        if campo in {c for c, _d in chaves}:
            raise S.StudioError("Cada campo entra uma vez só na ordenação.")
        chaves.append((campo, "desc" if (direcao or "").lower() == "desc" else "asc"))
    if not chaves:
        raise S.StudioError("Escolha o campo da ordenação.")
    if len(chaves) > 2:
        raise S.StudioError("Use no máximo duas chaves de ordenação.")
    return ", ".join(f"{c} desc" if d == "desc" else c for c, d in chaves)


def set_model_order(env, model: str, partes: list[tuple[str, str]] | None) -> str:
    """Define a ordenação padrão das listas do modelo. `None` (ou vazio) volta à do código. Devolve a ordem em vigor."""
    S.require_admin(env)
    conn = env.conn
    cls = registry.get(model) if model in registry else None
    if cls is None:
        raise S.StudioError("Modelo não encontrado.")
    base = S._state.get("orig_order", {}).get(model, cls._order)
    texto = normalize_order(cls, partes) if partes else None
    if texto is None or texto == base:
        conn.execute("DELETE FROM studio_model_order WHERE model=%s", (model,))
        texto = None
    else:
        conn.execute("""INSERT INTO studio_model_order (model, ordem) VALUES (%s,%s)
                        ON CONFLICT (model) DO UPDATE SET ordem=EXCLUDED.ordem, updated_at=now()""", (model, texto))
    S.audit(env, "ordem alterada", model, {"ordem": texto or base})
    S._bump(conn)
    S.load(conn)
    return texto or base


def _table(cls, name: str) -> str:
    return name if name.startswith("x_") else (cls._table or "")


def search_models(conn, q: str = "") -> list[dict]:
    items = all_models(conn)
    q = (q or "").strip().lower()
    if q:
        items = [m for m in items if q in m["model"].lower() or q in (m["label"] or "").lower()
                 or q in m["module"].lower()]
    return items


def get_model(conn, model: str) -> dict | None:
    return next((m for m in all_models(conn) if m["model"] == model), None)


# --------------------------------------------------------------------------- campos
def _field_kind(conn, model: str) -> dict[str, dict]:
    return {r["name"]: r for r in S._rows(conn, "SELECT * FROM studio_field WHERE model=%s", (model,))}


def fields(conn, model: str) -> list[dict]:
    """Campos de um modelo como na aba Campos do Odoo (base + personalizados)."""
    cls = registry.get(model)
    custom = _field_kind(conn, model)
    over = {r["name"]: r for r in S._rows(conn, "SELECT name, label, help FROM studio_field_override WHERE model=%s",
                                          (model,))}
    out = []
    for name, f in cls._fields.items():
        if name in _HIDDEN_FIELDS:
            continue
        c = custom.get(name)
        ttype = S._ttype_of(f)
        out.append({
            "name": name, "label": f.string or name, "ttype": ttype, "type_label": S.FIELD_TYPES.get(ttype, f.ttype),
            "required": bool(f.required), "readonly": bool(f.readonly), "store": bool(f.store), "indexed": bool(f.index),
            "relation": getattr(f, "comodel", None) or None, "inverse": getattr(f, "inverse", None) or None,
            "related": f.related or None, "depends": list(f.depends or ()),
            "compute": (c["compute"] if c else (f.compute if isinstance(f.compute, str) and not f.related else None)),
            "computed": bool(f.compute) and not f.related, "help": f.help or "",
            "custom": c is not None, "id": c["id"] if c else None, "module": c["module"] if c else module_of(cls),
            "kind_label": "Campo personalizado" if c else "Campo de base", "technical": name in _TECH_FIELDS,
            "copied": bool(f.store) and not f.readonly and name not in ("id", "codigo", "codigo_interno"),
            "ondelete": _ondelete(f), "domain": _domain(f), "overridden": name in over,
            "company_dependent": bool(f.company_dependent),
            "selection": list(getattr(f, "selection", []) or []) if ttype == "selection" else [],
            "selection_text": "\n".join(f"{a};{b}" for a, b in (getattr(f, "selection", []) or [])) if ttype == "selection" else "",
            "convertible": (type(f) is F.Char or isinstance(f, F.Selection)) and c is None,
        })
    out.sort(key=lambda x: x["technical"])  # campos de sincronização por último (a tela recolhe)
    return out


def _ondelete(f) -> str:
    if not isinstance(f, F.Many2one):
        return ""
    return "Restringir (não deixa excluir o registro ligado)"


def _domain(f) -> str:
    if isinstance(f, F.Many2one) and getattr(f, "check_company", False):
        return "[('company_id', 'in', [False] + company_ids)]"
    return ""


def get_field(conn, model: str, name: str) -> dict | None:
    if model not in registry:
        return None
    return next((x for x in fields(conn, model) if x["name"] == name), None)


def all_fields(conn, q: str = "") -> list[dict]:
    q = (q or "").strip().lower()
    out = []
    labels = {m["model"]: m["label"] for m in all_models(conn)}
    for model in sorted(registry.keys()):
        for f in fields(conn, model):
            if f["technical"]:
                continue
            row = {**f, "model": model, "model_label": labels.get(model, model)}
            if q and not (q in f["name"].lower() or q in f["label"].lower() or q in model.lower()):
                continue
            out.append(row)
    return out


def update_field(env, field_id, **data) -> None:
    """Edita um campo personalizado (o que não exige recriar a coluna)."""
    S.require_admin(env)
    conn = env.conn
    rows = S._rows(conn, "SELECT * FROM studio_field WHERE id=%s", (field_id,))
    if not rows:
        raise S.StudioError("Campo não encontrado.")
    f = rows[0]
    label = (data.get("label") if data.get("label") is not None else f["label"]).strip()
    if not label:
        raise S.StudioError("O rótulo não pode ficar vazio.")
    new: dict[str, Any] = {
        "label": label,
        "help": (data.get("help") if data.get("help") is not None else f["help"]).strip(),
        "required": bool(data.get("required", f["required"])),
        "readonly": bool(data.get("readonly", f["readonly"])),
        "indexed": bool(data.get("indexed", f["indexed"])),
        "compute": f["compute"], "depends": list(f["depends"] or []),
    }
    if f["compute"] and not f["related"]:
        new["readonly"] = True
        code = (data.get("compute") if data.get("compute") is not None else f["compute"]).strip()
        if not code:
            raise S.StudioError("Campo calculado precisa de uma expressão em Calcular.")
        try:
            validate_code(code, "eval")
        except SandboxError as e:
            raise S.StudioError(f"Cálculo inválido: {e}.") from None
        deps = data.get("depends")
        if deps is None:
            deps = new["depends"]
        elif isinstance(deps, str):
            deps = [d.strip() for d in re.split(r"[,\s]+", deps) if d.strip()]
        for d in deps:
            S._resolve_path(f["model"], d)
        new["compute"], new["depends"] = code, deps
    elif f["related"]:
        new["readonly"] = True
    if new["indexed"] != f["indexed"] and S._field_column(f) and f["module"] in S.installed_set(conn):
        idx = sql.Identifier((S._table_of(f["model"]) + "_" + f["name"] + "_idx")[:63])
        table, col = sql.Identifier(S._table_of(f["model"])), sql.Identifier(f["name"])
        create = sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} ({})").format(idx, table, col)
        drop = sql.SQL("DROP INDEX IF EXISTS {}").format(idx)
        if new["indexed"]:
            S._ddl(env, f["module"], f"cria índice {f['model']}.{f['name']}", create, drop)
        else:
            S._ddl(env, f["module"], f"remove índice {f['model']}.{f['name']}", drop, create)
    from psycopg.types.json import Jsonb

    conn.execute(
        """UPDATE studio_field SET label=%s, help=%s, required=%s, readonly=%s, indexed=%s, compute=%s, depends=%s
            WHERE id=%s""",
        (new["label"], new["help"], new["required"], new["readonly"], new["indexed"], new["compute"],
         Jsonb(new["depends"]), field_id))
    changed = {k: v for k, v in new.items() if v != (list(f[k] or []) if k == "depends" else f[k])}
    S.audit(env, "campo alterado", f"{f['model']}.{f['name']}", {k: str(v) for k, v in changed.items()})
    S._bump(conn)
    S.load(conn)
    if f["store"] and new["compute"] and new["compute"] != f["compute"]:
        S._backfill(env, field_ids=[field_id])


def parse_options(text) -> list[list[str]]:
    """"chave;Rótulo" por linha (ou só o texto, que vira a chave) → [[chave, rótulo], ...]."""
    if isinstance(text, list):
        return [[str(a).strip(), str(b).strip()] for a, b in text]
    out = []
    for ln in (text or "").splitlines():
        if not ln.strip():
            continue
        a, b = ln.split(";", 1) if ";" in ln else (S.slug(ln) or ln, ln)
        out.append([a.strip(), b.strip()])
    return out


def set_field_override(env, model: str, name: str, *, label: str | None = None, help: str | None = None,
                       required: bool | None = None, readonly: bool | None = None, selection=None) -> None:
    """Ajusta um campo de base sem mexer no código: rótulo, ajuda, obrigatório, somente leitura e lista de opções.

    ``None`` mantém o que já estava; texto vazio (rótulo/ajuda) ou ``selection=""`` volta ao do código.
    """
    S.require_admin(env)
    conn = env.conn
    cls = registry.get(model) if model in registry else None
    fld = cls._fields.get(name) if cls is not None else None
    if fld is None or name in _HIDDEN_FIELDS:
        raise S.StudioError("Campo não encontrado.")
    if getattr(fld, "custom", False):
        raise S.StudioError("Este campo é personalizado: edite pelo formulário completo.")
    o = S._state.get("orig", {}).get((model, name))
    base = o or {"obj": fld, "string": fld.string, "help": fld.help, "required": fld.required,
                 "readonly": fld.readonly, "selection": list(fld.selection) if isinstance(fld, F.Selection) else None}
    cur = (S._rows(conn, "SELECT * FROM studio_field_override WHERE model=%s AND name=%s", (model, name)) or [{}])[0]
    orig_fld = base["obj"]

    new_label = cur.get("label") if label is None else ((label or "").strip() or None)
    if new_label == base["string"]:
        new_label = None
    help_ = (cur.get("help") if help is None else (help or "").strip())
    if help_ is not None and help_ == (base["help"] or ""):
        help_ = None
    new_req = cur.get("required") if required is None else bool(required)
    if new_req is not None and new_req == bool(base["required"]):
        new_req = None
    new_ro = cur.get("readonly") if readonly is None else bool(readonly)
    if new_ro is not None and new_ro == bool(base["readonly"]):
        new_ro = None
    new_sel = cur.get("selection")
    if selection is not None:
        opts = parse_options(selection) if selection != "" else []
        if not opts:
            new_sel = None
        else:
            if not (type(orig_fld) is F.Char or isinstance(orig_fld, F.Selection)):
                raise S.StudioError("Só campos de texto curto ou de lista de opções podem ter opções.")
            keys = [a for a, _b in opts]
            if len(set(keys)) != len(keys) or "" in keys:
                raise S.StudioError("As opções precisam ter valores diferentes e não vazios (use chave;Rótulo).")
            new_sel = None if (base["selection"] is not None and [tuple(x) for x in opts] == [tuple(x) for x in base["selection"]]) else opts

    # o que já está gravado precisa caber na regra nova (vale para os dados que esta empresa enxerga)
    table = _table(cls, model)
    if orig_fld.column and not orig_fld.company_dependent and table:
        col = sql.Identifier(name)
        tab = sql.Identifier(table)
        if new_req and not base["required"]:
            n = conn.execute(sql.SQL("SELECT count(*) FROM {} WHERE {} IS NULL OR {}::text = ''").format(tab, col, col)).fetchone()[0]
            if n:
                raise S.StudioError(f"{n} registro(s) estão sem valor em {new_label or base['string']}. "
                                    "Preencha antes de tornar obrigatório.")
        if new_sel:
            valores = [r[0] for r in conn.execute(sql.SQL(
                "SELECT DISTINCT {}::text FROM {} WHERE {} IS NOT NULL AND {}::text <> ''").format(col, tab, col, col))]
            faltam = sorted(v for v in valores if v not in {a for a, _b in new_sel})
            if faltam:
                raise S.StudioError("Já existem registros com valores que não estão na lista: "
                                    + ", ".join(faltam[:6]) + (" …" if len(faltam) > 6 else "")
                                    + ". Inclua essas opções (chave;Rótulo).")

    if all(v is None for v in (new_label, help_, new_req, new_ro, new_sel)):
        conn.execute("DELETE FROM studio_field_override WHERE model=%s AND name=%s", (model, name))
    else:
        from psycopg.types.json import Jsonb

        conn.execute(
            """INSERT INTO studio_field_override (model, name, label, help, required, readonly, selection)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (model, name) DO UPDATE SET label=EXCLUDED.label, help=EXCLUDED.help,
                 required=EXCLUDED.required, readonly=EXCLUDED.readonly, selection=EXCLUDED.selection, updated_at=now()""",
            (model, name, new_label, help_, new_req, new_ro, Jsonb(new_sel) if new_sel else None))
    S.audit(env, "campo alterado", f"{model}.{name}",
            {"rótulo": new_label or base["string"], "ajuda": help_ or "",
             "obrigatório": str(new_req if new_req is not None else bool(base["required"])),
             "somente leitura": str(new_ro if new_ro is not None else bool(base["readonly"])),
             "opções": ", ".join(a for a, _b in (new_sel or []))})
    S._bump(conn)
    S.load(conn)


def save_grid(env, model: str, rows: list[dict], module: str | None = None) -> dict:
    """Salva a grade da aba Campos: rótulos, marcações, linhas novas e removidas."""
    S.require_admin(env)
    conn = env.conn
    current = {f["name"]: f for f in fields(conn, model)}
    out = {"criados": 0, "alterados": 0, "removidos": 0}
    for r in rows:
        name = (r.get("name") or "").strip()
        f = current.get(name) if not r.get("new") else None
        if r.get("new"):
            if not (r.get("label") or "").strip() and not name:
                continue  # linha nova em branco: ignora
            mod = module or S.model_owner(conn, model)
            if not mod or mod.startswith("mooduo_") and not mod.startswith("mooduo_x_"):
                mod = S.ensure_default_module(env, model)  # sem módulo escolhido: Personalizações
            S.add_field(env, module=mod, model=model, name=name, label=r.get("label") or "", ttype=r.get("ttype") or "char",
                        relation=r.get("relation") or "", required=r.get("required"), readonly=r.get("readonly"),
                        indexed=r.get("indexed"))
            out["criados"] += 1
            continue
        if f is None:
            continue
        if r.get("delete"):
            if not f["custom"]:
                raise S.StudioError(f"{f['label']} é um campo de base e não pode ser removido.")
            S.remove_field(env, f["id"])
            out["removidos"] += 1
            continue
        label = (r.get("label") or "").strip()
        if f["custom"]:
            ch = {"label": label or f["label"], "required": bool(r.get("required")),
                  "readonly": bool(r.get("readonly")) or f["computed"] or bool(f["related"]),
                  "indexed": bool(r.get("indexed"))}
            if any(ch[k] != f[k] for k in ch):
                update_field(env, f["id"], **ch)
                out["alterados"] += 1
        else:
            kw = {}
            if label and label != f["label"]:
                kw["label"] = label
            if r.get("flags"):  # a linha trouxe as caixas (Obrigatório / Somente leitura)
                if bool(r.get("required")) != f["required"]:
                    kw["required"] = bool(r.get("required"))
                if not f["computed"] and not f["related"] and bool(r.get("readonly")) != f["readonly"]:
                    kw["readonly"] = bool(r.get("readonly"))
            if kw:
                set_field_override(env, model, name, **kw)
                out["alterados"] += 1
    return out


# --------------------------------------------------------------------------- direitos e regras
def access_rights(model: str) -> list[dict]:
    """Direitos por grupo (o Mooduo tem dois papéis: usuário interno e administrador)."""
    cls = registry.get(model)
    code = RIGHTS_CODE.get(model, {})
    out = []
    for key, label in GROUPS:
        r, w, c, d = code.get(key, (True, True, True, True))
        if model.startswith(("studio.", "studio_")) and key == "usuario":
            r, w, c, d = (False, False, False, False)
        out.append({"group": key, "group_label": label, "name": f"{model} — {label.lower()}",
                    "read": r, "write": w, "create": c, "unlink": d,
                    "unlink_label": "Excluir" if cls._embedded else "Arquivar"})
    return out


def record_rules(conn, model: str) -> list[dict]:
    """Regras de registro: a regra de empresa do ORM e as políticas RLS do banco."""
    cls = registry.get(model)
    out = []
    if cls._company_scoped:
        out.append({"name": f"{cls._description or model}: empresas permitidas", "global": True, "source": "ORM",
                    "domain": "[('company_id', 'in', company_ids)]",
                    "help": "Só aparecem registros das empresas marcadas no seletor de empresas."})
    elif cls._company_shareable:
        out.append({"name": f"{cls._description or model}: empresas permitidas ou compartilhado", "global": True,
                    "source": "ORM",
                    "domain": "['|', '|', ('company_id', '=', False), ('company_id', 'in', company_ids),"
                              " ('compartilhado_com', 'in', company_ids)]",
                    "help": "Registros sem empresa valem para todas; os demais, só nas empresas permitidas"
                            " ou com quem foram compartilhados."})
    if cls._embedded:
        out.append({"name": f"{cls._description or model}: segue o registro pai", "global": True, "source": "ORM",
                    "domain": "[]", "help": "Linhas de grade: quem vê o registro pai vê as linhas."})
    table = _table(cls, model)
    if table:
        for name, cmd, qual, check in conn.execute(
                "SELECT policyname, cmd, qual, with_check FROM pg_policies WHERE tablename=%s ORDER BY policyname",
                (table,)).fetchall():
            out.append({"name": name, "global": True, "source": "Banco (RLS)", "domain": qual or check or "",
                        "check": check or "", "cmd": cmd,
                        "help": "Política de segurança da tabela (RLS FORCE): vale até para SQL direto."})
    return out


def all_rules(conn) -> list[dict]:
    out = []
    for m in all_models(conn):
        for r in record_rules(conn, m["model"]):
            out.append({**r, "model": m["model"], "model_label": m["label"]})
    return out


def all_rights() -> list[dict]:
    out = []
    for name in sorted(registry.keys()):
        cls = registry.get(name)
        for r in access_rights(name):
            out.append({**r, "model": name, "model_label": cls._description or name})
    return out


def views_of(conn, model: str) -> list:
    from mooduo import views as V

    return [v for v in V.all_views(conn) if v.model == model]


# --------------------------------------------------------------------------- menu
def create_menu(env, model: str) -> str:
    """Mostra o modelo personalizado na grade de apps (o módulo vira aplicativo)."""
    S.require_admin(env)
    conn = env.conn
    row = conn.execute("SELECT module, label FROM studio_model WHERE model=%s", (model,)).fetchone()
    if not row:
        raise S.StudioError("Modelos de base já têm menu no app deles.")
    module, label = row
    conn.execute("UPDATE studio_module SET application = true WHERE name=%s", (module,))
    S.audit(env, "menu criado", model, {"módulo": module})
    S._bump(conn)
    return f"/x/{model}"


def as_uuid(v) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except (TypeError, ValueError):
        return None
