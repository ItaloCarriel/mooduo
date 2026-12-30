"""Synthetic-only contract for future Evolution media recovery.

No HTTP call, database write, worker, public route or runtime integration. Callers
must authenticate the webhook first, and independently revalidate its persisted
item/account/tenant and placeholder before any future retrieval or write.

Evolution 2.3.8's getBase64FromMediaMessage selects the first matching provider
message ID in an instance and returns no message key. Verified source context
AND the original plaintext SHA-256 are mandatory; never trust a returned ID alone.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass

from . import evolution_chat_media as media
from . import evolution_chat_transport as provider

MAX_AGE_SECONDS = 900
MIMES = {
    "imageMessage": {"image/png", "image/jpeg", "image/webp"},
    "audioMessage": {"audio/ogg", "audio/mpeg", "audio/mp4", "audio/webm"},
}


@dataclass(frozen=True, repr=False)
class Evidence:
    account: provider.Identidade
    message_id: str
    number: str
    from_me: bool
    timestamp: int
    kind: str
    mime: str
    length: int
    sha256: bytes


def _digest(value):
    if isinstance(value, str) and len(value) == 44 and value.isascii():
        try:
            raw = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            return None
        return raw if len(raw) == 32 and base64.b64encode(raw).decode() == value else None
    if type(value) is dict and set(value) == {"type", "data"} and value["type"] == "Buffer":
        values = value["data"]
        if (type(values) is list and len(values) == 32
                and all(type(x) is int and 0 <= x <= 255 for x in values)):
            return bytes(values)
    # Evolution 2.3.8 prepareMessage converts Buffers to Uint8Array.
    # Axios serializes that typed array as an object of decimal index keys,
    # while Prisma's stored hash may use canonical base64. Decode only the
    # exact 32-byte wire shape; never infer an absent or partial digest.
    if type(value) is dict and len(value) == 32 and set(value) == {str(i) for i in range(32)}:
        values = [value[str(i)] for i in range(32)]
        if all(type(x) is int and 0 <= x <= 255 for x in values):
            return bytes(values)
    return None


def _length(value):
    if type(value) is dict and set(value) == {"low", "high", "unsigned"}:
        if type(value["high"]) is not int or value["high"] != 0 or value["unsigned"] is not True:
            return None
        value = value["low"]
    if isinstance(value, str) and value.isascii() and value.isdecimal() and 1 <= len(value) <= 7:
        value = int(value)
    return value if type(value) is int and 0 < value <= media.MAX_BYTES else None


def _mime(value):
    return value.split(";", 1)[0].strip().lower() if isinstance(value, str) else ""


def _stamp(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and 1 <= len(value) <= 12:
        value = int(value)
    return value if type(value) is int and value > 0 else None


def evidence_from_authenticated_event(account: provider.Identidade, payload, *, now: int) -> Evidence | None:
    """An already authenticated, fresh, exact account event; no recovery of old placeholders."""
    if (not isinstance(payload, dict) or payload.get("event") != "messages.upsert"
            or payload.get("instance") != account.instancia
            or provider.owner_ref(payload.get("sender")) != account.owner_ref):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    kind, stamp = data.get("messageType"), _stamp(data.get("messageTimestamp"))
    if (not isinstance(kind, str) or kind not in MIMES
            or stamp is None or type(now) is not int or not 0 <= now - stamp <= MAX_AGE_SECONDS):
        return None
    key, message = data.get("key"), data.get("message")
    if not isinstance(key, dict) or type(key.get("fromMe")) is not bool or not isinstance(message, dict):
        return None
    mid, number = key.get("id"), provider.numero_entrada(key)
    if not isinstance(mid, str) or not provider.MSG_ID.fullmatch(mid) or not number:
        return None
    # Never replace an attachment with bytes already present (including malformed bytes).
    if message.get("base64") not in (None, ""):
        return None
    field = message.get(kind)
    if not isinstance(field, dict):
        return None
    digest = _digest(field.get("fileSha256"))
    length, mime = _length(field.get("fileLength")), _mime(field.get("mimetype"))
    if digest is None or length is None or mime not in MIMES[kind]:
        return None
    return Evidence(account, mid, number, key["fromMe"], stamp, kind, mime, length, digest)


def lookup_query(evidence: Evidence) -> dict:
    """Minimal exact query; a response still requires independent validation."""
    return {"where": {"key": {"id": evidence.message_id, "remoteJid": evidence.number + "@s.whatsapp.net",
                              "remoteJidAlt": evidence.number + "@s.whatsapp.net", "fromMe": evidence.from_me},
                      "messageType": evidence.kind}, "offset": 2, "page": 1}


def source_matches(evidence: Evidence, response) -> bool:
    """Reject ambiguous provider records even when the remote filter says true."""
    if not isinstance(response, dict) or not isinstance(response.get("messages"), dict):
        return False
    result = response["messages"]
    if (type(result.get("total")) is not int or result["total"] != 1
            or type(result.get("pages")) is not int or result["pages"] != 1
            or type(result.get("currentPage")) is not int or result["currentPage"] != 1):
        return False
    records = result.get("records")
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return False
    row = records[0]
    key, message = row.get("key"), row.get("message")
    if (row.get("instanceId") != evidence.account.provider_id or row.get("messageType") != evidence.kind
            or _stamp(row.get("messageTimestamp")) != evidence.timestamp
            or not isinstance(key, dict) or key.get("id") != evidence.message_id
            or key.get("fromMe") is not evidence.from_me or provider.numero_entrada(key) != evidence.number
            or not isinstance(message, dict)):
        return False
    field = message.get(evidence.kind)
    if not isinstance(field, dict):
        return False
    digest = _digest(field.get("fileSha256"))
    return (digest is not None and hmac.compare_digest(digest, evidence.sha256)
            and _length(field.get("fileLength")) == evidence.length and _mime(field.get("mimetype")) == evidence.mime)


def validate_recovered(evidence: Evidence, source, response) -> media.Midia | None:
    """Validate a synthetic result only. No network or storage is performed.

    The returned base64 has no independent ID, so source context + original digest
    are checked together. Only plaintext exact bytes, no conversion or URLs.
    """
    if not source_matches(evidence, source) or not isinstance(response, dict):
        return None
    if response.get("mediaType") != evidence.kind or _mime(response.get("mimetype")) != evidence.mime:
        return None
    encoded = response.get("base64")
    if not isinstance(encoded, str) or len(encoded) > media.MAX_BASE64 or not encoded.isascii():
        return None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return None
    if len(raw) != evidence.length or not hmac.compare_digest(hashlib.sha256(raw).digest(), evidence.sha256):
        return None
    kind, label = media.TYPES[evidence.kind]
    valid = media._imagem(evidence.mime, raw) if kind == "imagem" else media._audio(evidence.mime, raw)
    return media.Midia(kind, label, "disponivel", evidence.mime, raw) if valid else None


@dataclass(frozen=True, repr=False)
class BoundItem:
    """An item selected and authorized from the local ledger, never from request fields."""
    account: provider.Identidade
    message_id: str
    number: str
    from_me: bool
    timestamp: int
    kind: str


def evidence_from_bound_item(item: BoundItem, response, *, now: int) -> Evidence | None:
    """For an explicit recent-item recovery, derive proof from the exact stored provider record.

    The local ledger contains the authenticated message key even when its original
    attachment hash was not retained. This is not a historical or bulk scanner.
    New webhook processing should prefer the original event hash.
    """
    if (not isinstance(item.kind, str) or item.kind not in MIMES
            or not isinstance(item.message_id, str) or not provider.MSG_ID.fullmatch(item.message_id)
            or not isinstance(item.number, str) or not provider.JID.fullmatch(item.number + "@s.whatsapp.net")
            or type(item.from_me) is not bool or type(item.timestamp) is not int or type(now) is not int
            or not 0 <= now - item.timestamp <= MAX_AGE_SECONDS
            or not isinstance(response, dict) or not isinstance(response.get("messages"), dict)):
        return None
    records = response["messages"].get("records")
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return None
    message = records[0].get("message")
    field = message.get(item.kind) if isinstance(message, dict) else None
    if not isinstance(field, dict):
        return None
    digest = _digest(field.get("fileSha256"))
    length, mime = _length(field.get("fileLength")), _mime(field.get("mimetype"))
    if digest is None or length is None or mime not in MIMES[item.kind]:
        return None
    evidence = Evidence(item.account, item.message_id, item.number, item.from_me, item.timestamp,
                        item.kind, mime, length, digest)
    return evidence if source_matches(evidence, response) else None
