"""Regras de automação (``base.automation``) e ações programadas (``ir.cron``), como no Odoo.

**Regra de automação**: um gatilho (criar, alterar, criar ou alterar, arquivar, ou *por tempo*), filtros
opcionais e uma ou mais **ações do servidor** (``actions.py``) executadas em ordem.

* *Quando mudar*: só dispara se algum destes campos foi alterado (alterar).
* *Antes da atualização*: o registro já precisava passar neste filtro **antes** do write (alterar).
* *Aplicar em*: o registro, depois da mudança, precisa passar neste filtro.
* *Por tempo*: dispara quando ``campo de data + atraso`` (ou ``- atraso``) chega; o agendador confere a
  janela entre a última execução e agora.

**Ação programada**: roda uma ação do servidor a cada ``N`` minutos/horas/dias/semanas/meses, na empresa
escolhida, sobre os registros que passam no filtro da ação. Cada execução fica numa transação própria:
se falhar, nada daquela execução é gravado e o erro aparece na própria ação programada.
"""

from __future__ import annotations

import calendar
import contextvars
import datetime as dt
import logging
import uuid
from typing import Any

from psycopg.types.json import Jsonb

from mooduo import clock
from mooduo.orm import Filter, post_write_hooks, pre_write_hooks, registry
from mooduo.orm import fields as F
from mooduo.orm import custo_studio_lab as CUSTO_STUDIO
from mooduo.orm.safe_api import parse_domain
from mooduo.uuid7 import uuid7

from . import actions as A
from .models import StudioError, _bump, _closure, _module_row, _need_installed, _rows, audit, installed_set, model_owner, \
    on_reload, require_admin

log = logging.getLogger("mooduo.studio.automacao")

TRIGGERS = {
    "ao_criar": "Ao criar",
    "ao_alterar": "Ao atualizar",
    "ao_criar_ou_alterar": "Ao criar e atualizar",
    "ao_arquivar": "Ao arquivar",
    "por_tempo": "Com base em data e hora",
}
HOOK_TRIGGERS = {"criado": ("ao_criar", "ao_criar_ou_alterar"), "alterado": ("ao_alterar", "ao_criar_ou_alterar"),
                 "arquivado": ("ao_arquivar",)}
UNITS = {"minutos": "Minutos", "horas": "Horas", "dias": "Dias", "semanas": "Semanas", "meses": "Meses"}
DIRECTIONS = {"depois": "Depois de", "antes": "Antes de"}
MAX_RECORDS = 5000

_cache: dict[str, Any] = {"auto": None, "cron": None}
on_reload(lambda: _cache.update(auto=None, cron=None))
_pre_state: contextvars.ContextVar[dict] = contextvars.ContextVar("studio_automation_pre", default={})


# --------------------------------------------------------------------------- tempo
def add_interval(base: dt.datetime, n: int, unit: str, sign: int = 1) -> dt.datetime:
    if unit == "minutos":
        return base + sign * dt.timedelta(minutes=n)
    if unit == "horas":
        return base + sign * dt.timedelta(hours=n)
    if unit == "dias":
        return base + sign * dt.timedelta(days=n)
    if unit == "semanas":
        return base + sign * dt.timedelta(weeks=n)
    if unit == "meses":
        m = base.month - 1 + sign * n
        year, month = base.year + m // 12, m % 12 + 1
        return base.replace(year=year, month=month, day=min(base.day, calendar.monthrange(year, month)[1]))
    raise StudioError("Unidade de tempo inválida.")


def next_after(base: dt.datetime, n: int, unit: str, now: dt.datetime) -> dt.datetime:
    """Próxima execução: soma o intervalo até passar de ``now`` (não acumula atrasos)."""
    nxt = add_interval(base, n, unit)
    while nxt <= now:
        nxt = add_interval(nxt, n, unit)
    return nxt


# --------------------------------------------------------------------------- regras de automação
def _validate_automation(conn, row: dict) -> None:
    if not row["name"].strip():
        raise StudioError("Dê um nome à regra (ex.: Avisar quando o preço passar de 100).")
    if not A._allowed_model(row["model"]):
        raise StudioError("Escolha um modelo válido para a regra.")
    if row["trigger"] not in TRIGGERS:
        raise StudioError("Escolha o gatilho da regra.")
    if not row["action_ids"]:
        raise StudioError("Escolha pelo menos uma ação do servidor para a regra executar.")
    by_id = {a["id"]: a for a in _rows(conn, "SELECT id, name, model FROM studio_action")}
    for aid in row["action_ids"]:
        a = by_id.get(aid)
        if a is None:
            raise StudioError("Uma das ações escolhidas não existe mais.")
        if a["model"] != row["model"]:
            raise StudioError(f"A ação {a['name']} é de outro cadastro: a regra e as ações precisam ser do mesmo modelo.")
    cls = registry.get(row["model"])
    from mooduo.orm import Environment

    fake = Environment(conn, user_id=None, company_id=None, company_ids=[])
    for chave, rotulo in (("domain", "Aplicar em"), ("pre_domain", "Antes da atualização")):
        try:
            parse_domain(row[chave], fake, cls)
        except Exception as e:  # noqa: BLE001
            raise StudioError(f"Filtro \"{rotulo}\" inválido: {e}") from None
    for f in row["trigger_fields"]:
        if f not in cls._fields:
            raise StudioError(f"O campo {f} (\"Quando mudar\") não existe.")
    if row["trigger"] == "por_tempo":
        fld = cls._fields.get(row["time_field"] or "")
        if fld is None or not isinstance(fld, (F.Date, F.Datetime)):
            raise StudioError("Escolha um campo de data ou de data e hora como referência de tempo.")
        if row["delay_number"] < 0:
            raise StudioError("O atraso não pode ser negativo.")
        if row["delay_unit"] not in UNITS or row["delay_direction"] not in DIRECTIONS:
            raise StudioError("Escolha a unidade e a direção do atraso.")
    elif row["trigger"] != "ao_alterar" and (row["trigger_fields"] or row["pre_domain"]):
        raise StudioError("\"Quando mudar\" e \"Antes da atualização\" só valem para o gatilho \"Ao atualizar\".")


def save_automation(env, *, module: str, name: str, model: str, trigger: str, action_ids, domain=None, pre_domain=None,
                    trigger_fields=None, time_field: str | None = None, delay_number: int = 0, delay_unit: str = "dias",
                    delay_direction: str = "depois", active: bool = True, automation_id=None) -> uuid.UUID:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    owner = model_owner(conn, model)
    if owner and owner not in _closure(conn, module):
        raise StudioError(f"O módulo precisa depender de {owner} para ter regras em {model}.")
    row = {"name": (name or "").strip(), "model": model, "trigger": trigger, "domain": domain or [],
           "pre_domain": pre_domain or [], "trigger_fields": list(trigger_fields or []),
           "action_ids": [uuid.UUID(str(x)) for x in (action_ids or [])], "time_field": time_field or None,
           "delay_number": int(delay_number or 0), "delay_unit": delay_unit or "dias",
           "delay_direction": delay_direction or "depois", "active": bool(active)}
    _validate_automation(conn, row)
    if automation_id:
        conn.execute(
            """UPDATE studio_automation SET module=%s, name=%s, model=%s, trigger=%s, trigger_fields=%s, pre_domain=%s,
                 domain=%s, time_field=%s, delay_number=%s, delay_unit=%s, delay_direction=%s,
                 last_run=CASE WHEN NOT active AND %s AND %s='por_tempo' THEN %s ELSE last_run END,
                 active=%s WHERE id=%s""",
            (module, row["name"], model, trigger, Jsonb(row["trigger_fields"]), Jsonb(row["pre_domain"]),
             Jsonb(row["domain"]), row["time_field"], row["delay_number"], row["delay_unit"], row["delay_direction"],
             row["active"], trigger, clock.now(), row["active"], automation_id))
        audit(env, "regra alterada", row["name"], {"modelo": model, "gatilho": trigger})
    else:
        automation_id = uuid7()
        conn.execute(
            """INSERT INTO studio_automation (id, module, name, model, trigger, trigger_fields, pre_domain, domain,
                 time_field, delay_number, delay_unit, delay_direction, active) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (automation_id, module, row["name"], model, trigger, Jsonb(row["trigger_fields"]), Jsonb(row["pre_domain"]),
             Jsonb(row["domain"]), row["time_field"], row["delay_number"], row["delay_unit"], row["delay_direction"],
             row["active"]))
        audit(env, "regra criada", row["name"], {"modelo": model, "gatilho": trigger})
    conn.execute("DELETE FROM studio_automation_action WHERE automation_id=%s", (automation_id,))
    for i, aid in enumerate(row["action_ids"], start=1):
        conn.execute("INSERT INTO studio_automation_action (automation_id, action_id, sequence) VALUES (%s,%s,%s)",
                     (automation_id, aid, i * 10))
    _bump(conn)
    _cache["auto"] = None
    return automation_id


def delete_automation(env, automation_id) -> None:
    require_admin(env)
    rows = _rows(env.conn, "SELECT name FROM studio_automation WHERE id=%s", (automation_id,))
    if not rows:
        raise StudioError("Regra não encontrada.")
    env.conn.execute("DELETE FROM studio_automation WHERE id=%s", (automation_id,))
    audit(env, "regra removida", rows[0]["name"])
    _bump(env.conn)
    _cache["auto"] = None


def automations(conn) -> list[dict]:
    if _cache["auto"] is None:
        inst = installed_set(conn)
        _cache["auto"] = [a for a in _rows(
            conn, """SELECT a.*, coalesce((SELECT array_agg(x.action_id ORDER BY x.sequence) FROM studio_automation_action x
                                           WHERE x.automation_id = a.id), '{}') AS action_ids
                       FROM studio_automation a ORDER BY a.sequence, a.created_at""") if a["module"] in inst]
    return _cache["auto"]


def run_automation(env, auto: dict, records, *, origem: str = "regra") -> int:
    """Roda as ações da regra nos registros que passam em \"Aplicar em\". Devolve quantos registros."""
    stack = A._running.get()
    key = ("regra", auto["id"])
    if key in stack or len(stack) >= 5:
        return 0
    token = A._running.set(stack + (key,))
    try:
        fresh = records.browse(records.ids)  # relê: outra regra pode ter mudado os registros
        recs = A._matching(env, auto, fresh if fresh else records)  # arquivado não aparece na busca: usa os de origem
        if not recs:
            return 0
        by_id = {a["id"]: a for a in A.actions(env.conn)}
        for aid in auto["action_ids"]:
            action = by_id.get(aid)
            if action is not None and action["active"]:
                A.run_action(env, {**action, "domain": []}, recs, origem=f"regra: {auto['name']}")
        audit(env, "regra executada", auto["name"], {"modelo": auto["model"], "registros": len(recs), "origem": origem})
        return len(recs)
    finally:
        A._running.reset(token)


def _pre_hook(records, vals: dict) -> None:
    """Antes do write: guarda quais registros passavam no filtro \"antes da atualização\" de cada regra."""
    if not records or "id" not in type(records)._fields:
        return
    try:
        rows = automations(records.env.conn)
    except Exception:  # noqa: BLE001 — Studio ainda não instalado neste banco
        return
    state = dict(_pre_state.get())
    for a in rows:
        if a["model"] == records._name and a["active"] and a["trigger"] == "ao_alterar" and a["pre_domain"]:
            dom = parse_domain(a["pre_domain"], records.env, type(records))
            CUSTO_STUDIO.validar_consulta(records, dom)
            state[a["id"]] = set(records.search(Filter.and_(Filter.in_("id", records.ids), dom)).ids)
    _pre_state.set(state)


def _post_hook(records, action: str) -> None:
    triggers = HOOK_TRIGGERS.get(action)
    if triggers is None or not records or "id" not in type(records)._fields:
        return
    try:
        rows = automations(records.env.conn)
    except Exception:  # noqa: BLE001
        return
    touched = getattr(records, "_touched", None)
    state = _pre_state.get()
    for a in rows:
        if a["model"] != records._name or not a["active"] or a["trigger"] not in triggers:
            continue
        recs = records
        CUSTO_STUDIO.validar_campos(records, a["trigger_fields"] or [])
        if action == "alterado" and a["trigger_fields"] and touched is not None and not set(a["trigger_fields"]) & touched:
            continue
        if action == "alterado" and a["id"] in state:
            ok = state[a["id"]]
            recs = records.search(Filter.in_("id", [i for i in records.ids if i in ok])) if ok else records.browse([])
        if recs:
            run_automation(records.env, a, recs)
    if action == "alterado" and state:
        _pre_state.set({})


if _pre_hook not in pre_write_hooks:
    pre_write_hooks.append(_pre_hook)
if _post_hook not in post_write_hooks:
    post_write_hooks.append(_post_hook)


def run_time_automations(conn, *, now: dt.datetime | None = None, company_ids=None) -> int:
    """Dispara as regras \"por tempo\": registros cuja data (+/- atraso) caiu entre a última execução e agora."""
    from mooduo import db

    now = now or clock.now()
    total = 0
    pend = [a for a in automations(conn) if a["active"] and a["trigger"] == "por_tempo"]
    if not pend:
        return 0
    if company_ids is None:
        from mooduo.addons.mooduo_sync.models import node_company_ids

        company_ids = node_company_ids(conn)
    # Keep business writes and the cursor in one transaction. A failing rule
    # must not discard its pending window or interrupt the other rules.
    for candidato in pend:
        try:
            with conn.transaction():
                current = _rows(conn, """SELECT a.*, coalesce(
                    (SELECT array_agg(x.action_id ORDER BY x.sequence) FROM studio_automation_action x
                     WHERE x.automation_id=a.id), '{}') AS action_ids
                    FROM studio_automation a WHERE a.id=%s AND a.active AND a.trigger='por_tempo'
                    FOR UPDATE OF a SKIP LOCKED""", (candidato["id"],))
                if not current or current[0]["last_run"] >= now or not company_ids:
                    continue
                a = current[0]
                done = _run_time_window(conn, a, company_ids, now, db)
                conn.execute("UPDATE studio_automation SET last_run=%s WHERE id=%s", (now, a["id"]))
            total += done
        except Exception:  # noqa: BLE001 - leave the failed window available for a retry
            log.exception("regra por tempo %s falhou", candidato["name"])
    _cache["auto"] = None
    return total


def _run_time_window(conn, a, company_ids, now, db):
    sign = -1 if a["delay_direction"] == "depois" else 1
    lo = add_interval(a["last_run"], a["delay_number"], a["delay_unit"], sign)
    hi = add_interval(now, a["delay_number"], a["delay_unit"], sign)
    campo = a["time_field"]
    fld = registry.get(a["model"])._fields[campo]
    if isinstance(fld, F.Date) and not isinstance(fld, F.Datetime):
        lo, hi = lo.date(), hi.date()
    janela = Filter.and_(Filter.gt(campo, lo), Filter.le(campo, hi))
    n = 0
    for cid in company_ids:
        with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
            model = env[a["model"]]
            CUSTO_STUDIO.validar_consulta(model, janela)
            ultimo = model.search(janela, limit=1, order="id desc")
            if not ultimo:
                continue
            janela_lote = Filter.and_(janela, Filter.le("id", ultimo.ids[0]))
            cursor = None
            while True:
                dom = janela_lote if cursor is None else Filter.and_(janela_lote, Filter.gt("id", cursor))
                recs = model.search(dom, limit=MAX_RECORDS, order="id")
                if not recs:
                    break
                cursor = recs.ids[-1]
                n += run_automation(env, a, recs, origem="tempo")
                if len(recs) < MAX_RECORDS:
                    break
    return n


# --------------------------------------------------------------------------- ações programadas
def _validate_cron(conn, row: dict) -> None:
    if not row["name"].strip():
        raise StudioError("Dê um nome à ação programada (ex.: Reenviar pendentes toda noite).")
    if row["interval_number"] < 1:
        raise StudioError("Repetir a cada: use um número maior que zero.")
    if row["interval_type"] not in UNITS:
        raise StudioError("Escolha a unidade do intervalo.")
    if not _rows(conn, "SELECT 1 FROM studio_action WHERE id=%s", (row["action_id"],)):
        raise StudioError("Escolha a ação do servidor que será executada.")
    if not _rows(conn, "SELECT 1 FROM core_company WHERE id=%s", (row["company_id"],)):
        raise StudioError("Escolha a empresa em que a ação roda.")


def save_cron(env, *, module: str, name: str, action_id, company_id, interval_number: int = 1,
              interval_type: str = "horas", next_run: dt.datetime | None = None, active: bool = True,
              priority: int = 5, cron_id=None) -> uuid.UUID:
    require_admin(env)
    conn = env.conn
    _module_row(conn, module)
    _need_installed(conn, module)
    row = {"name": (name or "").strip(), "action_id": uuid.UUID(str(action_id)) if action_id else None,
           "company_id": uuid.UUID(str(company_id)) if company_id else None, "interval_number": int(interval_number or 0),
           "interval_type": interval_type or "horas", "active": bool(active), "priority": int(priority or 5)}
    _validate_cron(conn, row)
    nxt = next_run or clock.now()
    if cron_id:
        conn.execute(
            """UPDATE studio_cron SET module=%s, name=%s, action_id=%s, company_id=%s, interval_number=%s, interval_type=%s,
                 next_run=%s, active=%s, priority=%s WHERE id=%s""",
            (module, row["name"], row["action_id"], row["company_id"], row["interval_number"], row["interval_type"], nxt,
             row["active"], row["priority"], cron_id))
        audit(env, "ação programada alterada", row["name"])
    else:
        cron_id = uuid7()
        conn.execute(
            """INSERT INTO studio_cron (id, module, name, action_id, company_id, interval_number, interval_type, next_run,
                 active, priority) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (cron_id, module, row["name"], row["action_id"], row["company_id"], row["interval_number"],
             row["interval_type"], nxt, row["active"], row["priority"]))
        audit(env, "ação programada criada", row["name"])
    _bump(conn)
    _cache["cron"] = None
    return cron_id


def delete_cron(env, cron_id) -> None:
    require_admin(env)
    rows = _rows(env.conn, "SELECT name FROM studio_cron WHERE id=%s", (cron_id,))
    if not rows:
        raise StudioError("Ação programada não encontrada.")
    env.conn.execute("DELETE FROM studio_cron WHERE id=%s", (cron_id,))
    audit(env, "ação programada removida", rows[0]["name"])
    _bump(env.conn)


def crons(conn) -> list[dict]:
    inst = installed_set(conn)
    return [c for c in _rows(conn, "SELECT * FROM studio_cron ORDER BY priority, next_run") if c["module"] in inst]


def _execute_cron(conn, cron: dict) -> dict:
    """Roda a ação da ação programada na empresa dela. Levanta se a ação falhar (o chamador desfaz a execução)."""
    from mooduo import db

    action = next((a for a in A.actions(conn) if a["id"] == cron["action_id"]), None)
    if action is None or not action["active"]:
        raise StudioError("A ação do servidor desta ação programada está desativada ou foi removida.")
    cid = cron["company_id"]
    with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
        model = env[action["model"]]
        dom = parse_domain(action["domain"], env, type(model))
        CUSTO_STUDIO.validar_consulta(model, dom)
        recs = model.search(dom, limit=MAX_RECORDS)
        res = A.run_action(env, {**action, "domain": []}, recs, once=True, origem=f"programada: {cron['name']}")
        audit(env, "ação programada executada", cron["name"], {"registros": res["n"], "mensagens": res["log"][:10]})
    return res


def run_cron(conn, cron_id, *, forced: bool = False, now: dt.datetime | None = None) -> dict:
    """Executa uma ação programada. ``forced`` = botão \"Executar agora\" (não mexe na próxima execução)."""
    now = now or clock.now()
    out = {"status": "ok", "erro": None, "n": 0, "log": []}
    with conn.transaction():
        row = conn.execute("SELECT id FROM studio_cron WHERE id=%s FOR UPDATE SKIP LOCKED", (cron_id,)).fetchone()
        if row is None:
            return {"status": "ocupada", "erro": "Esta ação programada já está rodando.", "n": 0, "log": []}
        cron = _rows(conn, "SELECT * FROM studio_cron WHERE id=%s", (cron_id,))[0]
        # Another scheduler may have already advanced this row after the first scan.
        if not forced and (not cron["active"] or cron["next_run"] > now):
            return {"status": "ignorada", "erro": None, "n": 0, "log": []}
        try:
            with conn.transaction():  # savepoint: se a ação falhar, nada dela fica gravado
                res = _execute_cron(conn, cron)
            out.update(n=res["n"], log=res["log"])
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            out.update(status="erro", erro=msg[:1000])
            log.warning("ação programada %s falhou: %s", cron["name"], msg)
        nxt = cron["next_run"] if forced else next_after(cron["next_run"], cron["interval_number"], cron["interval_type"], now)
        conn.execute("UPDATE studio_cron SET last_run=%s, last_status=%s, last_error=%s, next_run=%s WHERE id=%s",
                     (now, out["status"], out["erro"], nxt, cron_id))
    return out


def run_due_crons(conn, *, now: dt.datetime | None = None) -> list[tuple[str, dict]]:
    """Executa as ações programadas vencidas, da mais prioritária para a menos (um ciclo do agendador)."""
    now = now or clock.now()
    inst = installed_set(conn)
    due = [c for c in _rows(conn, "SELECT id, name, module FROM studio_cron WHERE active AND next_run <= %s "
                                   "ORDER BY priority, next_run", (now,)) if c["module"] in inst]
    return [(c["name"], run_cron(conn, c["id"], now=now)) for c in due]


def tick(conn, *, now: dt.datetime | None = None) -> dict:
    """Um ciclo completo do agendador: ações programadas vencidas e regras por tempo."""
    crons_done = run_due_crons(conn, now=now)
    return {"programadas": len(crons_done), "por_tempo": run_time_automations(conn, now=now)}
