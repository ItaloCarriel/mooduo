"""Bounded receive-only media for the isolated Evolution Chat pilot.

Only authenticated webhook-supplied bytes are accepted. Never fetch remote media
URLs, decrypt media keys, execute content, transcode, or accept an arbitrary MIME.
"""
from __future__ import annotations

import base64
import binascii
import os
from dataclasses import dataclass

MAX_BYTES = 4 * 1024 * 1024
MAX_BASE64 = ((MAX_BYTES + 2) // 3) * 4
MAX_ENVELOPE = 8 * 1024 * 1024
MAX_ACCOUNT = 128 * 1024 * 1024
TYPES = {"imageMessage": ("imagem", "Imagem"), "audioMessage": ("audio", "Áudio")}


@dataclass(frozen=True, repr=False)
class Midia:
    tipo: str
    corpo: str
    estado: str
    mime: str | None = None
    dados: bytes | None = None


def habilitado() -> bool:
    return os.getenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA") == "1"


def _imagem(mime, data):
    if mime == "image/png":
        return len(data) >= 33 and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR"
    if mime == "image/jpeg":
        return len(data) >= 8 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    if mime == "image/webp":
        return (len(data) >= 20 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
                and int.from_bytes(data[4:8], "little") + 8 == len(data))
    return False


def _mp3(data):
    start = 0
    if data.startswith(b"ID3"):
        if len(data) < 14 or any(x & 0x80 for x in data[6:10]):
            return False
        size = 0
        for x in data[6:10]:
            size = (size << 7) | x
        start = 10 + size + (10 if data[5] & 0x10 else 0)
    return (len(data) > start + 4 and data[start] == 0xff and data[start + 1] & 0xe0 == 0xe0
            and data[start + 1] & 0x06 != 0
            and data[start + 2] & 0xf0 not in (0, 0xf0))


def _audio(mime, data):
    if mime == "audio/ogg":
        return len(data) >= 48 and data.startswith(b"OggS\x00") and data[28:36] == b"OpusHead"
    if mime == "audio/mpeg":
        return _mp3(data)
    if mime == "audio/mp4":
        return (len(data) >= 24 and data[4:8] == b"ftyp"
                and data[8:12] in (b"M4A ", b"M4B ", b"isom", b"mp42", b"mp41")
                and b"soun" in data)
    if mime == "audio/webm":
        return len(data) >= 16 and data.startswith(b"\x1a\x45\xdf\xa3") and b"A_OPUS" in data
    return False


def interpretar(data) -> Midia | None:
    """Return a minimal attachment and caption or a non-sensitive placeholder.

    The caller authenticates the account and message key before calling this.
    Declared media type and base64 are merely untrusted hints; both are verified.
    """
    if not isinstance(data, dict):
        return None
    kind = data.get("messageType")
    if not isinstance(kind, str) or kind not in TYPES:
        return None
    tipo, etiqueta = TYPES[kind]
    message = data.get("message")
    field = message.get(kind) if isinstance(message, dict) else None
    if not isinstance(field, dict):
        return Midia(tipo, etiqueta, "indisponivel")
    caption = field.get("caption")
    corpo = (caption.strip() if isinstance(caption, str) and "\x00" not in caption
             and 1 <= len(caption.strip()) <= 4096 else etiqueta)
    if not habilitado() or not message.get("base64"):
        return Midia(tipo, corpo, "indisponivel")
    mime = field.get("mimetype")
    mime = mime.split(";", 1)[0].strip().lower() if isinstance(mime, str) else ""
    encoded = message["base64"]
    if not isinstance(encoded, str) or len(encoded) > MAX_BASE64 or not encoded.isascii():
        return Midia(tipo, corpo, "rejeitada")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return Midia(tipo, corpo, "rejeitada")
    valid = _imagem(mime, raw) if tipo == "imagem" else _audio(mime, raw)
    if not raw or len(raw) > MAX_BYTES or not valid:
        return Midia(tipo, corpo, "rejeitada")
    return Midia(tipo, corpo, "disponivel", mime, raw)
