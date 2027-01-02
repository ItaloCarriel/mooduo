"""Ações do servidor (``ir.actions.server``) e automações (``base.automation``).

Tipos: ``atualizar`` campos do registro, ``criar`` um registro (em qualquer modelo
liberado), ``codigo`` (avaliador seguro, com ``record``/``records``/``env``/``log``),
``enviar`` (gera de novo o evento na outbox para a nuvem) e ``varias`` (roda outras ações
em ordem, como "Executar várias ações" do Odoo).

Uma ação roda manualmente (menu "Ação" da lista/formulário), por uma **regra de automação**
(``automacao.py``: criar, alterar, arquivar, por tempo) ou por uma **ação programada**. Tudo roda
com o ``env`` de quem fez a ação, então valem as mesmas regras de empresa (ORM + RLS).
"""

from __future__ import annotations

import contextvars
import json
import uuid
from typing import Any

from psycopg.types.json import Jsonb

from mooduo.orm import Filter, registry
from mooduo.orm import custo_studio_lab as CUSTO_STUDIO
from mooduo.orm.safe_api import OP_LABELS, SafeRecords, names_for, parse_domain
from mooduo.orm.safe_eval import SandboxError, safe_eval, safe_exec, validate as validate_code
from mooduo.uuid7 import uuid7

from .models import StudioError, _bump, _module_row, _need_installed, _rows, audit, installed_set, model_owner, \
    require_admin, _closure, on_reload

KINDS = {"atualizar": "Atualizar o registro", "criar": "Criar um registro", "codigo": "Executar código",
         "varias": "Executar várias ações", "enviar": "Enviar de novo para a nuvem",
         "fiscal_pendentes": "Transmitir notas fiscais pendentes (NF-e/NFC-e)"}
ACTION_MODELS = {"core.produto", "core.parceiro", "entrada.item", "fin.conta_bancaria"}  # + modelos x_ do Studio
# Documento fiscal emitido só entra na ação nativa de transmitir pendentes: nada de atualizar/criar/código
# mexendo em XML, chave ou situação por automação.
MODELO_FISCAL_PENDENTES = "fiscal.emitido"

_running: contextvars.ContextVar[tuple] = contextvars.ContextVar("studio_actions_running", default=())
_cache: dict[str, Any] = {"rows": None}
on_reload(lambda: _cache.update(rows=None))


class ActionResult(dict):
    pass


def _allowed_model(model: str, kind: str | None = None) -> bool:
    if model == MODELO_FISCAL_PENDENTES:
        return model in registry and kind == "fiscal_pendentes"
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
    if row["kind"] not in KINDS:
        raise StudioError("Escolha o que a ação faz.")
    if row["kind"] == "fiscal_pendentes" and row["model"] != MODELO_FISCAL_PENDENTES:
        raise StudioError("Transmitir notas pendentes é a ação do modelo Documento fiscal emitido (fiscal.emitido).")
    if not _allowed_model(row["model"], row["kind"]):
        raise StudioError("Escolha um modelo válido para a ação.")
    cls = registry.get(row["model"])
    # primeiro a validação: registry.get de um modelo vazio/desconhecido levanta KeyError, não a mensagem clara
    if row["kind"] == "criar" and not _allowed_model(row["target_model"] or ""):
        raise StudioError("Escolha em qual cadastro o registro será criado.")
    target = registry.get(row["target_model"]) if row["kind"] == "criar" else cls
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
    if row["kind"] == "varias":
        _validate_children(conn, row)


def _validate_children(conn, row: dict) -> None:
    kids = row.get("child_ids") or []
    if not kids:
        raise StudioError("Escolha as ações que serão executadas, em ordem.")
    by_id = {a["id"]: a for a in _rows(conn, "SELECT id, name, model, kind FROM studio_action")}
    me = row.get("id")
    for k in kids:
        c = by_id.get(k)
        if c is None:
            raise StudioError("Uma das ações escolhidas não existe mais.")
        if c["model"] != row["model"]:
            raise StudioError(f"A ação {c['name']} é de outro cadastro: todas precisam ser do mesmo modelo.")
        if k == me:
            raise StudioError("Uma ação não pode executar a si mesma.")
    if me:  # ciclo: A executa B, que executa A
        seen, stack = set(), list(kids)
        while stack:
            cur = stack.pop()
            if cur == me:
                raise StudioError("Estas ações se executariam em círculo.")
            if cur in seen:
                continue
            seen.add(cur)
            stack += [r[0] for r in conn.execute("SELECT child_id FROM studio_action_child WHERE action_id=%s", (cur,))]


def save_action(env, *, module: str, name: str, model: str, kind: str, target_model: str | None = None,
                assignments=None, code: str | None = None, binding: bool = True, domain=None,
                child_ids=None, active: bool = True, action_id=None) -> uuid.UUID:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    owner = model_owner(conn, model)
    if owner and owner not in _closure(conn, module):
        raise StudioError(f"O módulo precisa depender de {owner} para ter ações em {model}.")
    row = {"name": (name or "").strip(), "model": model, "kind": kind, "target_model": target_model or None,
           "assignments": parse_assignments(assignments or []), "code": code or None, "binding": bool(binding),
           "domain": domain or [], "child_ids": [uuid.UUID(str(x)) for x in (child_ids or [])],
           "id": action_id, "active": bool(active)}
    _validate(conn, row)
    if action_id:
        conn.execute(
            """UPDATE studio_action SET module=%s, name=%s, model=%s, kind=%s, target_model=%s, assignments=%s, code=%s,
                 binding=%s, domain=%s, active=%s WHERE id=%s""",
            (module, row["name"], model, kind, row["target_model"], Jsonb(row["assignments"]), row["code"],
             row["binding"], Jsonb(row["domain"]), row["active"], action_id))
        audit(env, "ação alterada", row["name"], {"modelo": model, "tipo": kind})
    else:
        action_id = uuid7()
        conn.execute(
            """INSERT INTO studio_action (id, module, name, model, kind, target_model, assignments, code, binding,
                 domain, active) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (action_id, module, row["name"], model, kind, row["target_model"], Jsonb(row["assignments"]), row["code"],
             row["binding"], Jsonb(row["domain"]), row["active"]))
        audit(env, "ação criada", row["name"], {"modelo": model, "tipo": kind})
    conn.execute("DELETE FROM studio_action_child WHERE action_id=%s", (action_id,))
    if kind == "varias":
        for i, k in enumerate(row["child_ids"], start=1):
            conn.execute("INSERT INTO studio_action_child (action_id, child_id, sequence) VALUES (%s,%s,%s)",
                         (action_id, k, i * 10))
    _bump(conn)
    _cache["rows"] = None
    return action_id


def delete_action(env, action_id) -> None:
    require_admin(env)
    rows = _rows(env.conn, "SELECT name FROM studio_action WHERE id=%s", (action_id,))
    if not rows:
        raise StudioError("Ação não encontrada.")
    usos = [r[0] for r in env.conn.execute(
        """SELECT name FROM studio_automation WHERE id IN (SELECT automation_id FROM studio_automation_action WHERE action_id=%s)
           UNION SELECT name FROM studio_cron WHERE action_id=%s
           UNION SELECT name FROM studio_action WHERE id IN (SELECT action_id FROM studio_action_child WHERE child_id=%s)""",
        (action_id, action_id, action_id))]
    if usos:
        raise StudioError("Esta ação é usada por: " + ", ".join(usos) + ". Tire-a de lá antes de removê-la.")
    env.conn.execute("DELETE FROM studio_action WHERE id=%s", (action_id,))
    audit(env, "ação removida", rows[0]["name"])
    _bump(env.conn)
    _cache["rows"] = None


def actions(conn) -> list[dict]:
    if _cache["rows"] is None:
        inst = installed_set(conn)
        _cache["rows"] = [a for a in _rows(
            conn, """SELECT a.*, coalesce((SELECT array_agg(c.child_id ORDER BY c.sequence) FROM studio_action_child c
                                           WHERE c.action_id = a.id), '{}') AS child_ids
                       FROM studio_action a ORDER BY a.sequence, a.created_at""") if a["module"] in inst]
    return _cache["rows"]


def bound_actions(conn, model: str) -> list[dict]:
    """Ações que aparecem no menu "Ação" da lista/formulário do modelo."""
    return [a for a in actions(conn) if a["model"] == model and a["active"] and a["binding"]]


def _matching(env, action: dict, records):
    dom = parse_domain(action["domain"], env, type(records))
    CUSTO_STUDIO.validar_consulta(records, dom)
    if dom is Filter.TRUE or not records:
        return records
    return records.search(Filter.and_(Filter.in_("id", records.ids), dom))


def run_action(env, action: dict, records, *, manual: bool = False, once: bool = False,
               origem: str | None = None) -> dict:
    """Executa uma ação nos registros (filtrados pelo domínio). Devolve resumo + mensagens.

    ``once``: ação programada. O código roda uma vez mesmo sem registros (``records`` vazio).
    """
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
            CUSTO_STUDIO.validar_campos(target if target is not None else recs,
                                        [a["campo"] for a in action["assignments"]])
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
            if recs or once:
                safe_exec(action["code"], names_for(env, recs, writable=True, log=log))
        elif kind == "varias":
            by_id = {a["id"]: a for a in actions(env.conn)}
            for cid in action["child_ids"]:
                child = by_id.get(cid)
                if child is None or not child["active"]:
                    continue
                recs = recs.browse(recs.ids)  # cada ação filha lê os registros como a anterior os deixou
                log += run_action(env, child, recs, once=once, origem=origem)["log"]
        elif kind == "enviar":
            CUSTO_STUDIO.negar_reenvio(recs)
            if not getattr(type(recs), "_sync_publish", False):
                raise StudioError("Este cadastro não é enviado para a nuvem.")
            recs._do_write({}, "reenviado")
        elif kind == "fiscal_pendentes":
            # Ação nativa do Fiscal: transmite as pendentes da empresa do env (contingência, fila, retorno
            # desconhecido), consultando a chave antes de cada envio. Os registros do filtro são só a lista
            # que a ação programada enxerga; quem manda é a situação atual de cada nota.
            from mooduo.addons.mooduo_fiscal_br import pendentes

            resultado = pendentes.transmitir(env, origem=origem or "automação")
            log.append(resultado["mensagem"])
            log += resultado["detalhes"][:20]
            n = resultado["tentadas"]
            if manual or n or resultado["paradas"] or resultado["sem_conexao"]:
                audit(env, "ação executada", action["name"],
                      {"modelo": action["model"], "registros": n,
                       "origem": origem or ("manual" if manual else "automática"), "mensagens": log[:10],
                       "resultado": {k: resultado[k] for k in
                                     ("tentadas", "autorizadas", "denegadas", "rejeitadas", "consultadas",
                                      "paradas", "sem_conexao")}})
            return {"n": n, "log": log}
        n = len(recs)
    except SandboxError as e:
        raise StudioError(f"A ação {action['name']} falhou: {e}.") from None
    finally:
        _running.reset(token)
    if manual or n:
        audit(env, "ação executada", action["name"], {"modelo": action["model"], "registros": n,
                                                      "origem": origem or ("manual" if manual else "automática"),
                                                      "mensagens": log[:10]})
    return {"n": n, "log": log}
