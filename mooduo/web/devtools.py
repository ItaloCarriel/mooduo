"""Modo desenvolvedor (a baratinha do Odoo): ``?debug=1`` liga; ``?debug=0`` desliga.

O estado fica no usuário (``developer_mode``), então volta em todo login. Só quem é desenvolvedor vê a
baratinha. O menu mostra, para o que está na tela, o modelo, a visão, os filtros, o registro e atalhos
para ações, segurança e o terminal.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import uuid

DESLIGAR = {"0", "false", "no", "off", "nao", "não"}
_OCULTOS = {"__raw__", "__computing__"}


def _gravar(user_id, ligado_modo: bool) -> None:
    from .. import db

    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("UPDATE core_user SET developer_mode=%s WHERE id=%s AND is_developer",
                         (ligado_modo, user_id))


def atualizar_sessao(request, ctx: dict | None = None) -> None:
    """Lê ``?debug=`` da URL, guarda na sessão e no usuário (só se ele for desenvolvedor)."""
    valor = request.query_params.get("debug")
    if valor is None or not ctx or not ctx.get("user", {}).get("is_developer"):
        return
    ligar = valor.strip().lower() not in DESLIGAR
    if ligar:
        request.session["debug"] = valor.strip() or "1"
    else:
        request.session.pop("debug", None)
    ctx["user"]["developer_mode"] = ligar
    _gravar(ctx["user"]["id"], ligar)


def ligado(request, ctx: dict | None) -> bool:
    user = (ctx or {}).get("user") or {}
    return bool(user.get("is_developer") and (request.session.get("debug") or user.get("developer_mode")))


def _json(v):
    if isinstance(v, (uuid.UUID, decimal.Decimal)):
        return str(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<binário, {len(bytes(v))} bytes>"
    if isinstance(v, set):
        return sorted(map(str, v))
    return str(v)


def _chain(view, exts) -> list:
    if view is None:
        return []
    return [(view.xml_id, "Visão principal", None)] + [(e.xml_id, "Herdada", e.priority) for e in exts]


def contexto(model: str, *, rec=None, view=None, vtype: str | None = None, exts=(), conn=None) -> dict:
    """Dados do menu de desenvolvedor para a tela atual. ``rec`` é um recordset de um registro."""
    from ..orm import registry

    cls = registry.get(model) if model in registry else None
    search_chain: list = []
    if conn is not None and model in registry:
        from .. import views as V

        try:
            _root, sv, se = V.resolve(conn, model, "search")
        except Exception:  # noqa: BLE001 — modelo sem visão de busca: o menu oferece "Criar filtros da busca"
            sv, se = None, []
        search_chain = _chain(sv, se)
    out = {"model": model, "label": (cls._description if cls else "") or model, "table": getattr(cls, "_table", ""),
           "vtype": vtype, "view": getattr(view, "xml_id", None), "view_source": getattr(view, "source", None),
           # visão principal + as extensões aplicadas: é o que de fato desenha a tela em que a pessoa está
           "chain": _chain(view, exts), "search_chain": search_chain,
           "rid": None, "meta": None, "data_json": None}
    if rec is not None and getattr(rec, "_records", None):
        row = {k: v for k, v in rec._records[0].items() if k not in _OCULTOS}
        out["rid"] = str(row.get("id"))
        out["meta"] = [
            ("ID", row.get("id")), ("Criado em", row.get("local_created_at") or row.get("created_at")),
            ("Última alteração", row.get("local_updated_at")), ("Versão", row.get("version")),
            ("Relógio híbrido (HLC)", row.get("hlc")), ("Nó de origem", row.get("origin_node_id")),
            ("Situação de envio", row.get("sync_status")), ("Empresa", row.get("company_id")),
            ("Tabela", out["table"]),
        ]
        out["meta"] = [(k, "" if v is None else _json(v)) for k, v in out["meta"] if v not in (None, "") or k == "ID"]
        out["data_json"] = json.dumps(row, default=_json, ensure_ascii=False, indent=2, sort_keys=True)
    return out
