"""Servidor MCP nativo do Mooduo.

O catálogo é derivado do registro de modelos em cada chamada de ``tools/list``.
Assim, instalar um módulo torna seus modelos disponíveis automaticamente, sempre
respeitando as ACLs, regras de empresa e regras de registro do usuário do token.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import db
from ..addons.mooduo_service import acesso as AC
from ..orm import AccessError, DomainError
from ..orm.registry import registry
from ..orm.safe_api import parse_domain

router = APIRouter()

_SECRET_WORDS = ("password", "senha", "token", "secret", "segredo", "credential", "chave_privada")
_OPS = ("search", "read", "create", "write")


def _rpc_error(request_id, code: int, message: str):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (uuid.UUID, dt.date, dt.datetime, Decimal)):
        return str(value)
    return value


def _safe_field(name: str) -> bool:
    low = name.lower()
    return not any(word in low for word in _SECRET_WORDS)


def _fields(model_cls, *, writable: bool = False) -> list[str]:
    result = []
    for name, fld in model_cls._fields.items():
        if not fld.column or not _safe_field(name):
            continue
        if writable and (fld.readonly or name == "id"):
            continue
        result.append(name)
    return sorted(result)


def _tool_name(model: str, operation: str) -> str:
    return "mooduo_{}_{}".format(model.replace(".", "_"), operation)


def _model_from_tool(name: str):
    for model_name in registry:
        for operation in _OPS:
            if name == _tool_name(model_name, operation):
                return model_name, operation
    return None, None


def _schema(model_cls, operation: str) -> dict[str, Any]:
    readable = _fields(model_cls)
    writable = _fields(model_cls, writable=True)
    if operation == "search":
        return {
            "type": "object",
            "properties": {
                "domain": {"description": "Filtro Mooduo: lista de [campo, operador, valor].", "type": ["array", "object"]},
                "fields": {"type": "array", "items": {"type": "string", "enum": readable}},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "offset": {"type": "integer", "minimum": 0},
                "order": {"type": "string"},
            },
        }
    if operation == "read":
        return {
            "type": "object",
            "required": ["ids"],
            "properties": {
                "ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "fields": {"type": "array", "items": {"type": "string", "enum": readable}},
            },
        }
    if operation == "create":
        return {"type": "object", "required": ["values"], "properties": {
            "values": {"type": "object", "additionalProperties": True, "description": "Campos graváveis: " + ", ".join(writable)},
        }}
    return {"type": "object", "required": ["ids", "values"], "properties": {
        "ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "values": {"type": "object", "additionalProperties": True, "description": "Campos graváveis: " + ", ".join(writable)},
    }}


def _catalog(env) -> list[dict[str, Any]]:
    tools = []
    for model_name in sorted(registry):
        if model_name not in env:
            continue
        model_cls = registry[model_name]
        for operation in _OPS:
            if not env.acesso.pode(model_name, "read" if operation in ("search", "read") else operation):
                continue
            tools.append({
                "name": _tool_name(model_name, operation),
                "description": f"{operation} no modelo {model_name} do Mooduo, respeitando empresa e regras de acesso.",
                "inputSchema": _schema(model_cls, operation),
            })
    return tools


def _select_fields(model_cls, requested):
    allowed = set(_fields(model_cls))
    if not requested:
        return sorted(allowed)
    if not isinstance(requested, list) or any(not isinstance(x, str) for x in requested):
        raise ValueError("fields precisa ser uma lista de nomes")
    invalid = sorted(set(requested) - allowed)
    if invalid:
        raise ValueError("campos não disponíveis: " + ", ".join(invalid))
    return list(dict.fromkeys(requested))


def _records(rows, fields):
    out = []
    for row in rows:
        out.append({"id": str(row["id"]), **{field: _jsonable(row.get(field)) for field in fields if field in row}})
    return out


def _execute(env, model_name: str, operation: str, args: dict) -> dict:
    model_cls = registry[model_name]
    model = env[model_name]
    if operation in ("search", "read"):
        env.acesso.exigir(model_name, "read")
    else:
        env.acesso.exigir(model_name, operation)

    if operation == "search":
        domain = parse_domain(args.get("domain"), env, model_cls)
        limit = min(max(int(args.get("limit") or 50), 1), 100)
        offset = max(int(args.get("offset") or 0), 0)
        rows = model.search(domain, order=args.get("order") or None, limit=limit, offset=offset)
        fields = _select_fields(model_cls, args.get("fields"))
        return {"model": model_name, "records": _records(rows._records, fields), "count": len(rows)}

    if operation == "read":
        ids = args.get("ids")
        if not isinstance(ids, list) or not ids:
            raise ValueError("ids precisa ser uma lista não vazia")
        if len(ids) > 100:
            raise ValueError("no máximo 100 ids por chamada")
        rows = model.browse(ids)
        fields = _select_fields(model_cls, args.get("fields"))
        return {"model": model_name, "records": _records(rows._records, fields), "count": len(rows)}

    values = args.get("values")
    if not isinstance(values, dict) or not values:
        raise ValueError("values precisa ser um objeto não vazio")
    invalid = sorted(set(values) - set(_fields(model_cls, writable=True)))
    if invalid:
        raise ValueError("campos não graváveis: " + ", ".join(invalid))

    if operation == "create":
        created = model.create(values)
        return {"model": model_name, "records": _records(created._records, _fields(model_cls)), "count": len(created)}

    ids = args.get("ids")
    if not isinstance(ids, list) or not ids:
        raise ValueError("ids precisa ser uma lista não vazia")
    if len(ids) > 100:
        raise ValueError("no máximo 100 ids por chamada")
    records = model.browse(ids)
    records.write(values)
    return {"model": model_name, "records": _records(records._records, _fields(model_cls)), "count": len(records)}


def _auth(request: Request):
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    with db.init_pool().connection() as conn:
        data = AC.resolver_token(conn, token)
    if not data:
        raise PermissionError("token inválido ou vencido")
    return data


@router.post("/mcp")
async def mcp(request: Request):
    request_id = None
    try:
        data = await request.json()
        request_id = data.get("id")
        if data.get("jsonrpc") != "2.0":
            return JSONResponse(_rpc_error(request_id, -32600, "JSON-RPC 2.0 obrigatório"), status_code=400)
        auth = _auth(request)
        method = data.get("method")
        params = data.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {"listChanged": True}},
                      "serverInfo": {"name": "Mooduo MCP", "version": "1.0"}}
        elif method == "ping":
            result = {}
        else:
            with db.pooled_env(user_id=auth["user_id"], company_id=auth["empresa_id"], company_ids=[auth["empresa_id"]]) as env:
                if method == "tools/list":
                    result = {"tools": _catalog(env)}
                elif method == "tools/call":
                    name = params.get("name")
                    model_name, operation = _model_from_tool(name or "")
                    if not model_name or not operation or model_name not in env:
                        raise ValueError("ferramenta inexistente")
                    payload = _execute(env, model_name, operation, params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
                              "structuredContent": payload, "isError": False}
                else:
                    raise ValueError(f"método MCP não suportado: {method}")
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})
    except PermissionError as exc:
        return JSONResponse(_rpc_error(request_id, -32001, str(exc)), status_code=401)
    except (AccessError, DomainError, ValueError, TypeError) as exc:
        return JSONResponse(_rpc_error(request_id, -32602, str(exc)), status_code=400)
    except Exception as exc:  # noqa: BLE001 — nunca vazar detalhes internos pelo MCP
        return JSONResponse(_rpc_error(request_id, -32603, "erro interno do servidor MCP"), status_code=500)
