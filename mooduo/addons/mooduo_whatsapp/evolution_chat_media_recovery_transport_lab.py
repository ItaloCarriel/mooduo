"""Injected-transport-only laboratory; never performs live requests by default."""
from __future__ import annotations

import json
import urllib.request

from . import evolution_chat_media as media
from . import evolution_chat_media_recovery_lab as lab
from . import evolution_chat_transport as provider

MAX_LOOKUP = 256 * 1024
MAX_RESULT = media.MAX_BASE64 + 64 * 1024
TIMEOUT = 12


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _post(account, key, operation, body, maximum, *, abrir):
    """Only fixed provider paths and externally bounded response; no implicit network."""
    if (not callable(abrir) or not isinstance(key, str) or not key or len(key) > 4096
            or any(ord(c) < 32 for c in key)
            or not provider.INSTANCIA.fullmatch(account.instancia)
            or operation not in ("findMessages", "getBase64FromMediaMessage")):
        return None
    try:
        url = provider.origin(account.origin) + "/chat/" + operation + "/" + account.instancia
        request = urllib.request.Request(url, method="POST", headers={"apikey": key,
                                         "Content-Type": "application/json", "Accept": "application/json"},
                                         data=json.dumps(body, ensure_ascii=True).encode())
        with abrir(request, timeout=TIMEOUT) as response:
            if response.status not in (200, 201):
                return None
            size = response.headers.get("Content-Length")
            if size is not None and (not size.isascii() or not size.isdecimal()
                                     or len(size) > 9 or int(size) > maximum):
                return None
            result = response.read(maximum + 1)
        if len(result) > maximum:
            return None
        return json.loads(result, object_pairs_hook=_object)
    except Exception:  # noqa: BLE001 — never reveal credentials, provider body, or exception details
        return None


def _find(account, item, key, *, abrir):
    body = {"where": {"key": {"id": item.message_id, "remoteJid": item.number + "@s.whatsapp.net",
                              "remoteJidAlt": item.number + "@s.whatsapp.net", "fromMe": item.from_me},
                      "messageType": item.kind}, "offset": 2, "page": 1}
    return _post(account, key, "findMessages", body, MAX_LOOKUP, abrir=abrir)


def recover_lab(item: lab.BoundItem, key, *, now: int, abrir, authenticate, same_binding):
    """Mock-only end-to-end transport contract for one recent authorized ledger item.

    The caller supplies independent account verification and item binding checks.
    A real implementation must use the no-proxy/no-redirect opener and durable
    single-item reservation, lock/fence and per-account budgets. This function
    has no production entry point; mocks are the only tested transport.
    """
    if (not callable(abrir) or not callable(authenticate) or not callable(same_binding)
            or type(item.timestamp) is not int or type(now) is not int
            or not 0 <= now - item.timestamp <= lab.MAX_AGE_SECONDS
            or not isinstance(item.message_id, str) or not provider.MSG_ID.fullmatch(item.message_id)
            or not isinstance(item.number, str) or not provider.JID.fullmatch(item.number + "@s.whatsapp.net")
            or type(item.from_me) is not bool or not isinstance(item.kind, str) or item.kind not in lab.MIMES):
        return None
    try:
        if authenticate() != item.account or same_binding() is not True:
            return None
        source = _find(item.account, item, key, abrir=abrir)
        evidence = lab.evidence_from_bound_item(item, source, now=now)
        if evidence is None or authenticate() != item.account or same_binding() is not True:
            return None
        # This API internally looks up by ID. Do not pass keys/URLs/file secrets.
        # Exact source and plaintext digest verification are mandatory.
        response = _post(item.account, key, "getBase64FromMediaMessage",
                         {"message": {"key": {"id": item.message_id}}, "convertToMp4": False},
                         MAX_RESULT, abrir=abrir)
        result = lab.validate_recovered(evidence, source, response)
        if result is None or authenticate() != item.account or same_binding() is not True:
            return None
        return result
    except Exception:  # noqa: BLE001 — no external response details
        return None


def _recover_proved(evidence: lab.Evidence, key, *, now: int, abrir, authenticate, same_binding, max_age):
    """For a queued authenticated event, never replace its original digest with a provider-provided one."""
    if (not callable(abrir) or not callable(authenticate) or not callable(same_binding)
            or not isinstance(evidence, lab.Evidence) or type(evidence.timestamp) is not int
            or type(now) is not int or not 0 <= now - evidence.timestamp <= max_age
            or not isinstance(evidence.message_id, str) or not provider.MSG_ID.fullmatch(evidence.message_id)
            or not isinstance(evidence.number, str) or not provider.JID.fullmatch(evidence.number + "@s.whatsapp.net")
            or type(evidence.from_me) is not bool or not isinstance(evidence.kind, str) or evidence.kind not in lab.MIMES):
        return None
    try:
        if authenticate() != evidence.account or same_binding() is not True:
            return None
        source = _find(evidence.account, evidence, key, abrir=abrir)
        if not lab.source_matches(evidence, source) or authenticate() != evidence.account or same_binding() is not True:
            return None
        response = _post(evidence.account, key, "getBase64FromMediaMessage",
                         {"message": {"key": {"id": evidence.message_id}}, "convertToMp4": False},
                         MAX_RESULT, abrir=abrir)
        result = lab.validate_recovered(evidence, source, response)
        if result is None or authenticate() != evidence.account or same_binding() is not True:
            return None
        return result
    except Exception:  # noqa: BLE001 — no external response details
        return None


def recover_event_lab(evidence: lab.Evidence, key, *, now: int, abrir, authenticate, same_binding):
    """The original automatic path remains limited to the fresh webhook window."""
    return _recover_proved(evidence, key, now=now, abrir=abrir, authenticate=authenticate,
                           same_binding=same_binding, max_age=lab.MAX_AGE_SECONDS)


def recover_selected_event(evidence: lab.Evidence, key, *, now: int, abrir, authenticate, same_binding):
    """Only a durable explicit selected-item lease with retained original proof may call this."""
    if (not isinstance(evidence, lab.Evidence) or type(evidence.timestamp) is not int
            or type(now) is not int or not 16 * 60 <= now - evidence.timestamp <= 48 * 60 * 60):
        return None
    return _recover_proved(evidence, key, now=now, abrir=abrir, authenticate=authenticate,
                           same_binding=same_binding, max_age=48 * 60 * 60)
