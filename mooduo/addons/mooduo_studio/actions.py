"""Ações do servidor (``ir.actions.server``) e automações (``base.automation``).

Tipos: ``atualizar`` campos do registro, ``criar`` um registro (em qualquer modelo
liberado), ``codigo`` (avaliador seguro, com ``record``/``records``/``env``/``log``) e
``enviar`` (gera de novo o evento na outbox para a nuvem).

Gatilhos: ``manual`` (menu "Ação" da lista/formulário), ``ao_criar``, ``ao_alterar``,
``ao_arquivar``, com filtro tipado opcional. Tudo roda com o ``env`` de quem fez a
ação, então valem as mesmas regras de empresa (ORM + RLS).
"""

from __future__ import annotations

import contextvars
import json
import uuid
from typing import Any

from psycopg.types.json import Jsonb

from mooduo.orm import Filter, post_write_hooks, registry
from mooduo.orm.safe_api import OP_LABELS, SafeRecords, names_for, parse_domain
from mooduo.orm.safe_eval import SandboxError, safe_eval, safe_exec, validate as validate_code
from mooduo.uuid7 import uuid7

from .models import StudioError, _bump, _module_row, _need_installed, _rows, audit, installed_set, model_owner, \
    require_admin, _closure, on_reload

KINDS = {"atualizar": "Atualizar campos do registro", "criar": "Criar um registro", "codigo": "Executar código",
         "enviar": "Enviar de novo para a nuvem"}
TRIGGERS = {"manual": "Só quando alguém escolher no menu Ação", "ao_criar": "Ao criar um registro",
            "ao_alterar": "Ao alterar um registro", "ao_arquivar": "Ao arquivar um registro"}
HOOK_ACTION = {"criado": "ao_criar", "alterado": "ao_alterar", "arquivado": "ao_arquivar"}
ACTION_MODELS = {"core.produto", "core.parceiro"}  # + modelos x_ do Studio

_running: contextvars.ContextVar[tuple] = contextvars.ContextVar("studio_actions_running", default=())
_cache: dict[str, Any] = {"rows": None}
on_reload(lambda: _cache.update(rows=None))


class ActionResult(dict):
    pass


def _allowed_model(model: str) -> bool:
    return model in registry and (model in ACTION_MODELS or model.startswith("x_"))


def parse_assignments(text_or_list) -> list[dict]:
    """``campo = expressão`` por linha (ou lista pronta) → [{campo, tipo, valor}]."""
    if isinstance(text_or_list, list):
        return text_or_list
    out = []
    for i, line in enumerate((text_or_list or "").splitlines(), start=1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        if "=" not in line:
            raise StudioError(f"Linha {i}: use campo = valor (ex.: x_status = 'novo').")
        campo, expr = line.split("=", 1)
        out.append({"campo": campo.strip(), "tipo": "expressao", "valor": expr.strip()})
    return out


def parse_conditions(rows: list[tuple]) -> list:
    """Linhas do construtor de filtro (campo, operador, valor) → filtro tipado."""
    out = []
    for campo, op, valor in rows:
        if not campo:
            continue
        if op not in OP_LABELS:
            raise StudioError("Escolha um operador válido no filtro.")
        if op in ("vazio", "preenchido"):
            out.append([campo, op, None])
            continue
        v: Any = valor
        if isinstance(valor, str):
            low = valor.strip().lower()
            if low in ("sim", "true", "verdadeiro"):
                v = True
            elif low in ("não", "nao", "false", "falso"):
                v = False
            else:
                try:
                    v = json.loads(valor) if valor.strip()[:1] in "[0123456789-\"" else valor
                except ValueError:
                    v = valor
        out.append([campo, op, v])
    return out


def _validate(conn, row: dict) -> None:
    if not row["name"].strip():
        raise StudioError("Dê um nome à ação (ex.: Marcar como revisado).")
    if not _allowed_model(row["model"]):
        raise StudioError("Escolha um modelo válido para a ação.")
    if row["kind"] not in KINDS:
        raise StudioError("Escolha o que a ação faz.")
    if row["trigger"] not in TRIGGERS:
        raise StudioError("Escolha quando a ação roda.")
    cls = registry.get(row["model"])
    target = registry.get(row["target_model"]) if row["kind"] == "criar" else cls
    if row["kind"] == "criar" and not _allowed_model(row["target_model"] or ""):
        raise StudioError("Escolha em qual cadastro o registro será criado.")
    if row["kind"] in ("atualizar", "criar"):
        if not row["assignments"]:
            raise StudioError("Diga quais campos recebem quais valores (um por linha: campo = valor).")
        for a in row["assignments"]:
            f = target._fields.get(a["campo"])
            if f is None:
                raise StudioError(f"O campo {a['campo']} não existe em {target._description or target._name}.")
            if f.readonly and a["campo"] != "company_id":
                raise StudioError(f"O campo {f.string} não pode ser alterado (é calculado ou somente leitura).")
            if a.get("tipo") == "expressao":
                try:
                    validate_code(a["valor"], "eval")
                except SandboxError as e:
                    raise StudioError(f"{a['campo']}: {e}.") from None
    if row["kind"] == "codigo":
        try:
            validate_code(row["code"] or "", "exec")
        except SandboxError as e:
            raise StudioError(f"Código inválido: {e}.") from None
    try:
        from mooduo.orm import Environment

        fake = Environment(conn, user_id=None, company_id=None, company_ids=[])
        parse_domain(row["domain"], fake, cls)
    except Exception as e:  # noqa: BLE001
        raise StudioError(f"Filtro inválido: {e}") from None
    for f in row["trigger_fields"]:
        if f not in cls._fields:
            raise StudioError(f"O campo {f} (gatilho) não existe.")


def save_action(env, *, module: str, name: str, model: str, kind: str, target_model: str | None = None,
                assignments=None, code: str | None = None, binding: bool = True, trigger: str = "manual",
                domain=None, trigger_fields=None, active: bool = True, action_id=None) -> uuid.UUID:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    owner = model_owner(conn, model)
    if owner and owner not in _closure(conn, module):
        raise StudioError(f"O módulo precisa depender de {owner} para ter ações em {model}.")
    row = {"name": (name or "").strip(), "model": model, "kind": kind, "target_model": target_model or None,
           "assignments": parse_assignments(assignments or []), "code": code or None, "binding": bool(binding),
           "trigger": trigger or "manual", "domain": domain or [], "trigger_fields": list(trigger_fields or []),
           "active": bool(active)}
    _validate(conn, row)
    if action_id:
        conn.execute(
            """UPDATE studio_action SET module=%s, name=%s, model=%s, kind=%s, target_model=%s, assignments=%s, code=%s,
                 binding=%s, trigger=%s, domain=%s, trigger_fields=%s, active=%s WHERE id=%s""",
            (module, row["name"], model, kind, row["target_model"], Jsonb(row["assignments"]), row["code"],
             row["binding"], row["trigger"], Jsonb(row["domain"]), Jsonb(row["trigger_fields"]), row["active"], action_id))
        audit(env, "ação alterada", row["name"], {"modelo": model, "tipo": kind, "gatilho": row["trigger"]})
    else:
        action_id = uuid7()
        conn.execute(
            """INSERT INTO studio_action (id, module, name, model, kind, target_model, assignments, code, binding,
                 trigger, domain, trigger_fields, active) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (action_id, module, row["name"], model, kind, row["target_model"], Jsonb(row["assignments"]), row["code"],
             row["binding"], row["trigger"], Jsonb(row["domain"]), Jsonb(row["trigger_fields"]), row["active"]))
        audit(env, "ação criada", row["name"], {"modelo": model, "tipo": kind, "gatilho": row["trigger"]})
    _bump(conn)
    _cache["rows"] = None
    return action_id


def delete_action(env, action_id) -> None:
    require_admin(env)
    rows = _rows(env.conn, "SELECT name FROM studio_action WHERE id=%s", (action_id,))
    if not rows:
        raise StudioError("Ação não encontrada.")
    env.conn.execute("DELETE FROM studio_action WHERE id=%s", (action_id,))
    audit(env, "ação removida", rows[0]["name"])
    _bump(env.conn)
    _cache["rows"] = None


def actions(conn) -> list[dict]:
    if _cache["rows"] is None:
        inst = installed_set(conn)
        _cache["rows"] = [a for a in _rows(conn, "SELECT * FROM studio_action ORDER BY sequence, created_at")
                          if a["module"] in inst]
    return _cache["rows"]


def bound_actions(conn, model: str) -> list[dict]:
    """Ações que aparecem no menu "Ação" da lista/formulário do modelo."""
    return [a for a in actions(conn) if a["model"] == model and a["active"] and a["binding"]]


def _matching(env, action: dict, records):
    dom = parse_domain(action["domain"], env, type(records))
    if dom is Filter.TRUE or not records:
        return records
    return records.search(Filter.and_(Filter.in_("id", records.ids), dom))


def run_action(env, action: dict, records, *, manual: bool = False) -> dict:
    """Executa uma ação nos registros (filtrados pelo domínio). Devolve resumo + mensagens."""
    if manual and not action["active"]:
        raise StudioError("Esta ação está desativada.")
    if type(records)._name != action["model"]:
        raise StudioError("A ação é de outro modelo.")
    stack = _running.get()
    if action["id"] in stack or len(stack) >= 5:
        return {"n": 0, "log": ["ação ignorada para não entrar em ciclo"]}
    token = _running.set(stack + (action["id"],))
    log: list[str] = []
    try:
        recs = _matching(env, action, records)
        kind = action["kind"]
        if kind in ("atualizar", "criar"):
            target = env[action["target_model"]] if kind == "criar" else None
            for rec in recs:
                vals = {}
                names = names_for(env, rec, writable=False)
                for a in action["assignments"]:
                    v = safe_eval(a["valor"], names) if a.get("tipo") == "expressao" else a["valor"]
                    if isinstance(v, SafeRecords):
                        v = v._rows[0]["id"] if len(v) == 1 else None
                    vals[a["campo"]] = v
                if kind == "atualizar":
                    changed = {k: v for k, v in vals.items() if rec._records[0].get(k) != v}
                    if changed:
                        rec.write(changed)
                else:
                    target.create(vals)
        elif kind == "codigo":
            if recs:
                safe_exec(action["code"], names_for(env, recs, writable=True, log=log))
        elif kind == "enviar":
            if not getattr(type(recs), "_sync_publish", False):
                raise StudioError("Este cadastro não é enviado para a nuvem.")
            recs._do_write({}, "reenviado")
        n = len(recs)
    except SandboxError as e:
        raise StudioError(f"A ação {action['name']} falhou: {e}.") from None
    finally:
        _running.reset(token)
    if manual or n:
        audit(env, "ação executada", action["name"], {"modelo": action["model"], "registros": n,
                                                      "gatilho": "manual" if manual else action["trigger"],
                                                      "mensagens": log[:10]})
    return {"n": n, "log": log}


def _automation_hook(records, action: str) -> None:
    trig = HOOK_ACTION.get(action)
    if trig is None or not records or "id" not in type(records)._fields:
        return
    conn = records.env.conn
    try:
        rows = actions(conn)
    except Exception:  # noqa: BLE001 — Studio ainda não instalado neste banco
        return
    touched = getattr(records, "_touched", None)
    for a in rows:
        if a["model"] == records._name and a["active"] and a["trigger"] == trig:
            if trig == "ao_alterar" and a["trigger_fields"] and touched is not None \
                    and not set(a["trigger_fields"]) & touched:
                continue
            run_action(records.env, a, records)


if _automation_hook not in post_write_hooks:
    post_write_hooks.append(_automation_hook)
