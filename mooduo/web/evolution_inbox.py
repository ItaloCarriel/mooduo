"""Opt-in local inbox state. A viewport exposure is not a provider read receipt.

All persistence is delegated to the account/user-scoped service. GETs only issue
signed snapshots of the inbound UUIDs actually returned in the authorized view.
The browser reports visible rendered items; the server cannot prove human reading.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from uuid import UUID

from fastapi import HTTPException
from itsdangerous import BadData, URLSafeTimedSerializer

from ..addons.mooduo_whatsapp import evolution_chat as chat
from ..addons.mooduo_whatsapp import evolution_chat_local_state as state
from .csrf import CSRFMiddleware

SNAPSHOT_TTL = 60
MAX_BODY = 16384
MAX_TOKEN = 8192


def habilitado(env):
    if os.getenv("MOODUO_WA_EVOLUTION_CHAT_LOCAL_STATE") != "1":
        return False
    return bool(env.conn.execute(
        """SELECT to_regclass('wa_evo_conversa_usuario') IS NOT NULL
           AND to_regclass('wa_evo_entrada_vista') IS NOT NULL"""
    ).fetchone()[0])


def _ids(values):
    if not isinstance(values, list) or len(values) > state.MAX_VISIVEIS:
        raise ValueError("Seleção inválida")
    result = []
    for value in values:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError("Seleção inválida")
        parsed = str(UUID(value))
        if parsed != value:
            raise ValueError("Seleção inválida")
        result.append(parsed)
    if len(set(result)) != len(result):
        raise ValueError("Seleção inválida")
    return result


def _serializer(session, secret=None):
    csrf = session.get("csrf")
    if not isinstance(csrf, str) or not csrf or not session.get("uid"):
        raise ValueError("Sessão inválida")
    if secret is None:
        from ..config import settings
        secret = settings.secret_key
    key = hmac.new(secret.encode(), ("mooduo-evo-snapshot:" + csrf).encode(), hashlib.sha256).digest()
    return URLSafeTimedSerializer(key, salt="mooduo-evo-exposicao-v1",
                                  signer_kwargs={"digest_method": hashlib.sha256})


def _claims(session, scope, conversa, ids):
    company, account, user = map(str, scope)
    if str(session.get("uid")) != user:
        raise ValueError("Sessão inválida")
    return {"v": 1, "empresa": company, "conta": account, "usuario": user,
            "conversa": str(conversa), "entradas": _ids(ids)}


def snapshot(session, scope, conversa, ids, *, secret=None):
    return _serializer(session, secret).dumps(_claims(session, scope, conversa, ids))


def verificar_snapshot(session, scope, conversa, token, ids, *, secret=None):
    ids = _ids(ids)
    if not isinstance(token, str) or not 1 <= len(token) <= MAX_TOKEN or not ids:
        raise ValueError("Seleção inválida")
    try:
        claims = _serializer(session, secret).loads(token, max_age=SNAPSHOT_TTL)
    except BadData:
        raise ValueError("Seleção inválida") from None
    if not isinstance(claims, dict):
        raise ValueError("Seleção inválida")
    permitidos = _ids(claims.get("entradas"))
    if claims != _claims(session, scope, conversa, permitidos) or not set(ids) <= set(permitidos):
        raise ValueError("Seleção inválida")
    return ids


def exigir_csrf(request):
    # The native middleware protects every normal session POST. This route also
    # fails closed if that middleware is globally in logging/off mode, or when
    # an inappropriate bearer header would otherwise exempt a request.
    expected = request.session.get("csrf")
    supplied = request.headers.get("x-csrf-token")
    headers = {k.lower(): v for k, v in request.scope.get("headers", [])}
    if (not request.session.get("uid") or not isinstance(expected, str) or not expected or not supplied
            or not hmac.compare_digest(expected.encode(), supplied.encode())
            or request.headers.get("authorization")
            or request.headers.get("origin") == "null"
            or request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")
            or CSRFMiddleware._origem_estranha(headers)):
        raise HTTPException(403, "Sessão ou origem inválida.")


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Chave repetida")
        result[key] = value
    return result


async def ler_json(request, keys):
    # Bounded body before parsing; reject implicit bool coercion or extra keys
    # in the route, and do not echo supplied identifiers/token in any error.
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise HTTPException(415, "Formato inválido.")
    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BODY:
                raise HTTPException(413, "Seleção muito grande.")
            data.extend(chunk)
        payload = json.loads(data, object_pairs_hook=_json_object)
    except (UnicodeError, ValueError, RecursionError):
        raise HTTPException(422, "Seleção inválida.") from None
    if not isinstance(payload, dict) or payload.keys() != set(keys):
        raise HTTPException(422, "Seleção inválida.")
    return payload


def carregar(env, request, q, conversa=None):
    """Existing scoped ledger + optional state attached only to returned rows."""
    resumo = chat.resumo(env, q)
    ficha = chat.ficha(env, conversa) if conversa else None
    if not resumo.get("vinculada") or not habilitado(env):
        return resumo, ficha
    scope = state._escopo(env)
    rows = resumo["conversas"]
    states = state.resumir(env, [r["id"] for r in rows])
    for row in rows:
        local = states.get(row["id"])
        if local is not None:
            row.update(local)
    resumo["estado_local_ativo"] = True
    if ficha:
        local = states.get(ficha["id"])
        if local is None:
            local = state.resumir(env, [ficha["id"]]).get(ficha["id"])
        if local is not None and scope == state._escopo(env):
            ficha.update(local)
            entradas = [m["id"] for m in ficha["mensagens"] if m["direcao"] == "entrada"]
            try:
                ficha["vistos_token"] = snapshot(request.session, scope, conversa, entradas)
            except ValueError:
                # An absent session token is never a reason to allow exposure
                # writes. The conversation itself remains available read-only.
                ficha.pop("vistos_token", None)
    return resumo, ficha


def marcar_visiveis(env, request, conversa, token, ids):
    if not habilitado(env):
        raise HTTPException(404, "Estado local indisponível.")
    scope = state._escopo(env, lock=True)
    try:
        validos = verificar_snapshot(request.session, scope, conversa, token, ids)
    except ValueError:
        raise HTTPException(409, "Visualização desatualizada. Atualize a conversa.") from None
    # The authenticated account is locked in the same transaction; the service
    # also locks the exact conversation and validates every inbound UUID.
    state.marcar_visiveis(env, conversa, validos)


def favoritar(env, conversa, valor):
    if not habilitado(env):
        raise HTTPException(404, "Estado local indisponível.")
    if type(valor) is not bool:
        raise HTTPException(422, "Favorito inválido.")
    state.favoritar(env, conversa, valor)
