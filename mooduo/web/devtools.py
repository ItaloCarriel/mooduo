"""Modo desenvolvedor (a baratinha do Odoo): ``?debug=1`` (ou ``assets,tests``…) liga; ``?debug=0`` desliga.

O estado fica na sessão (vale nas próximas páginas) e só administradores veem. O menu mostra, para o que está
na tela, o modelo, a visão, o registro (metadados e dados) e atalhos para segurança e automação.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import uuid

DESLIGAR = {"0", "false", "no", "off", "nao", "não"}
_OCULTOS = {"__raw__", "__computing__"}


def atualizar_sessao(request) -> None:
    """Lê ``?debug=`` da URL e guarda na sessão."""
    valor = request.query_params.get("debug")
    if valor is None:
        return
    if valor.strip().lower() in DESLIGAR:
        request.session.pop("debug", None)
    else:
        request.session["debug"] = valor.strip() or "1"


def ligado(request, ctx: dict | None) -> bool:
    return bool(ctx and ctx.get("user", {}).get("is_admin") and request.session.get("debug"))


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


def contexto(model: str, *, rec=None, view=None, vtype: str | None = None, exts=()) -> dict:
    """Dados do menu de desenvolvedor para a tela atual. ``rec`` é um recordset de um registro."""
    from ..orm import registry

    cls = registry.get(model) if model in registry else None
    out = {"model": model, "label": (cls._description if cls else "") or model, "table": getattr(cls, "_table", ""),
           "vtype": vtype, "view": getattr(view, "xml_id", None), "view_source": getattr(view, "source", None),
           # visão principal + as extensões aplicadas: é o que de fato desenha a tela em que a pessoa está
           "chain": ([(view.xml_id, "Visão principal", None)] if view is not None else [])
           + [(e.xml_id, "Herdada", e.priority) for e in exts],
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
