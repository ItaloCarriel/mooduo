"""Offline contract for user-selected attachments to an Evolution 2.3.8 conversation.

No routes, network calls, uploads, storage or enabling switch. This is deliberately
not an alternative dispatcher to the existing durable reservation/claim ledger.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import re
import warnings
from dataclasses import dataclass
from uuid import UUID

from PIL import Image

from . import evolution_chat_transport as transport

MAX_BYTES = 4 * 1024 * 1024
MAX_ACCOUNT = 128 * 1024 * 1024
MAX_PIXELS = 12_000_000
MAX_AUDIO_SAMPLES = 48000 * 300


class AnexoErro(ValueError):
    """Safe rejection without the filename, user data or provider response."""


@dataclass(frozen=True, repr=False)
class Anexo:
    tipo: str
    origem: str
    mime: str
    nome: str
    dados: bytes
    sha256: str


def _imagem(dados: bytes, mime: str) -> bytes:
    formatos = {"image/jpeg": "JPEG", "image/png": "PNG"}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(dados), formats=[formatos[mime]]) as imagem:
                if imagem.format != formatos[mime] or imagem.width * imagem.height > MAX_PIXELS:
                    raise ValueError()
                if getattr(imagem, "n_frames", 1) != 1:
                    raise ValueError()
                imagem.load()
                rgb = imagem.convert("RGB")
                # Produce an independent pixel-only image, not a copy of source
                # metadata, EXIF, trailing bytes, ICC profile or embedded chunks.
                limpa = Image.frombytes("RGB", rgb.size, rgb.tobytes())
                saida = io.BytesIO()
                limpa.save(saida, format="JPEG", quality=85, optimize=False)
                return saida.getvalue()
    except Exception:  # noqa: BLE001 — malformed or oversized images fail closed
        raise AnexoErro("Imagem inválida ou muito grande.") from None


def _tabela_crc() -> tuple[int, ...]:
    tabela = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
        tabela.append(crc)
    return tuple(tabela)


_CRC = _tabela_crc()


def _crc_ogg(pagina: bytes) -> int:
    crc = 0
    for idx, byte in enumerate(pagina):
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC[(crc >> 24) ^ (0 if 22 <= idx < 26 else byte)]
    return crc


def _opus(dados: bytes) -> bool:
    """Validate bounded Ogg framing, single Opus stream, checksums and duration.

    This is container validation, not a codec decode or antivirus guarantee.
    """
    pos = seq = ultimo = 0
    serial = None
    eos = False
    pacotes = 0
    incompleto = bytearray()
    while pos < len(dados):
        if eos or len(dados) - pos < 27:
            return False
        cab = dados[pos:pos + 27]
        if cab[:5] != b"OggS\x00" or cab[5] & ~7:
            return False
        flags = cab[5]
        if bool(flags & 2) != (seq == 0) or bool(flags & 1) != bool(incompleto):
            return False
        ns = cab[26]
        if not ns or ns + 27 > len(dados) - pos:
            return False
        segmentos = dados[pos + 27:pos + 27 + ns]
        fim = pos + 27 + ns + sum(segmentos)
        if fim > len(dados) or int.from_bytes(cab[18:22], "little") != seq:
            return False
        if serial is None:
            serial = cab[14:18]
        elif serial != cab[14:18]:
            return False
        pagina = dados[pos:fim]
        if _crc_ogg(pagina) != int.from_bytes(cab[22:26], "little"):
            return False
        amostra = int.from_bytes(cab[6:14], "little")
        if amostra != 0xFFFFFFFFFFFFFFFF:
            if amostra < ultimo or amostra > MAX_AUDIO_SAMPLES:
                return False
            ultimo = amostra
        ini = pos + 27 + ns
        for segmento in segmentos:
            incompleto += dados[ini:ini + segmento]
            ini += segmento
            if len(incompleto) > 65536:
                return False
            if segmento != 255:
                p = bytes(incompleto)
                if pacotes == 0 and (len(p) != 19 or p[:8] != b"OpusHead" or p[8] != 1
                                     or p[9] not in (1, 2) or p[18] != 0):
                    return False
                if pacotes == 1 and (len(p) < 16 or p[:8] != b"OpusTags"):
                    return False
                if pacotes > 1 and not 1 <= len(p) <= 1275:
                    return False
                pacotes += 1
                incompleto.clear()
        seq += 1
        pos = fim
        eos = bool(flags & 4)
    return pos == len(dados) and eos and not incompleto and pacotes >= 3 and ultimo > 0


def _texto(dados: bytes) -> bool:
    try:
        s = dados.decode("utf-8", errors="strict")
    except UnicodeError:
        return False
    # Only a literal UTF-8 text file, never HTML/SVG/script or a container.
    return bool(s.strip()) and all(c in "\t\r\n" or c.isprintable() for c in s) and "<" not in s


def preparar(dados: bytes, mime: str, nome: str, origem: str, *, confirmado: bool) -> Anexo:
    """Validate explicitly selected bytes; no URL, paths, arbitrary MIME or filename."""
    if confirmado is not True:
        raise AnexoErro("Confirme o envio deste anexo.")
    if type(dados) is not bytes or not 1 <= len(dados) <= MAX_BYTES:
        raise AnexoErro("Anexo vazio ou acima de 4 MiB.")
    if not isinstance(nome, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}\.[A-Za-z0-9]{1,5}", nome):
        raise AnexoErro("Nome de arquivo inválido.")
    extensao = nome.rsplit(".", 1)[1].lower()
    if mime == "image/jpeg" and extensao in ("jpg", "jpeg") and origem in ("arquivo", "camera"):
        novo = _imagem(dados, mime)
        tipo, mime, nome = "imagem", "image/jpeg", "imagem.jpg"
    elif mime == "image/png" and extensao == "png" and origem in ("arquivo", "camera"):
        novo = _imagem(dados, mime)
        tipo, mime, nome = "imagem", "image/jpeg", "imagem.jpg"
    elif mime == "audio/ogg" and extensao in ("ogg", "opus") and origem in ("arquivo", "microfone") and _opus(dados):
        novo = dados
        tipo, mime, nome = "audio", "audio/ogg", "audio.ogg"
    elif mime == "text/plain" and extensao == "txt" and origem == "arquivo" and _texto(dados):
        novo = dados
        tipo, mime, nome = "documento", "text/plain", "documento.txt"
    else:
        raise AnexoErro("Formato ou origem não suportado para envio.")
    if not 1 <= len(novo) <= MAX_BYTES:
        raise AnexoErro("Anexo convertido acima de 4 MiB.")
    return Anexo(tipo, origem, mime, nome, novo, hashlib.sha256(novo).hexdigest())


@dataclass(frozen=True, repr=False)
class ReservaAnexo:
    empresa: UUID
    conta: UUID
    conversa: UUID
    item: UUID
    nonce: UUID
    autor: UUID
    conta_ref: str
    destino: str
    sha256: str
    tipo: str
    origem: str


def contrato(reserva: ReservaAnexo, anexo: Anexo, identidade: transport.Identidade, *,
             usado_conta: int, confirmado: bool) -> tuple[str, dict]:
    """Construct payload only after a matching durable claim and quota check.

    The future dispatcher must reload this binding from a committed row under
    RLS/account lock, with consent/ACL checks, not accept it from the browser.
    No network call occurs here.
    """
    if (confirmado is not True or type(usado_conta) is not int or usado_conta < 0
            or not 1 <= len(anexo.dados) <= MAX_BYTES or usado_conta + len(anexo.dados) > MAX_ACCOUNT
            or not all(isinstance(v, UUID) for v in (reserva.empresa, reserva.conta, reserva.conversa,
                                                    reserva.item, reserva.nonce, reserva.autor))
            or not isinstance(reserva.destino, str) or not transport.JID.fullmatch(reserva.destino + "@s.whatsapp.net")
            or reserva.conta_ref != identidade.conta_ref
            or not transport.INSTANCIA.fullmatch(identidade.instancia)
            or reserva.tipo != anexo.tipo or reserva.origem != anexo.origem
            or not hmac.compare_digest(reserva.sha256, anexo.sha256)
            or not hmac.compare_digest(anexo.sha256, hashlib.sha256(anexo.dados).hexdigest())):
        raise AnexoErro("Tentativa, conta ou limite de anexos não confirmado.")
    # Only closed, local-byte payload construction. No client-controlled
    # captions, URLs, filenames, mentions, delays or quoted messages.
    media = base64.b64encode(anexo.dados).decode("ascii")
    prefix = transport.origin(identidade.origin) + "/message/"
    if anexo.tipo == "audio" and anexo.mime == "audio/ogg" and anexo.nome == "audio.ogg" and _opus(anexo.dados):
        # Do NOT invoke processAudio: encoding=false bypasses the optionally
        # external AUDIO_CONVERTER.API_URL in the official 2.3.8 implementation.
        return prefix + "sendWhatsAppAudio/" + identidade.instancia, {
            "number": reserva.destino, "audio": media, "encoding": False}
    if anexo.tipo == "imagem" and anexo.mime == "image/jpeg" and anexo.nome == "imagem.jpg":
        # Canonical pixel JPEG generated above; Evolution itself recodes again.
        if not anexo.dados.startswith(b"\xff\xd8\xff") or not anexo.dados.endswith(b"\xff\xd9"):
            raise AnexoErro("Imagem inválida.")
        kind = "image"
    elif anexo.tipo == "documento" and anexo.mime == "text/plain" and anexo.nome == "documento.txt" and _texto(anexo.dados):
        kind = "document"
    else:
        raise AnexoErro("Formato de envio não confirmado.")
    return prefix + "sendMedia/" + identidade.instancia, {
        "number": reserva.destino, "mediatype": kind, "mimetype": anexo.mime,
        "fileName": anexo.nome, "media": media}


def confirmar_ack(reserva: ReservaAnexo, resposta: dict) -> str:
    """Only an actual provider ACK, never delivery/read or photo byte equality."""
    kind = {"imagem": "imageMessage", "audio": "audioMessage", "documento": "documentMessage"}.get(reserva.tipo)
    key = resposta.get("key") if isinstance(resposta, dict) else None
    mid = key.get("id") if isinstance(key, dict) else None
    msg = resposta.get("message") if isinstance(resposta, dict) else None
    if (kind is None or not isinstance(mid, str) or not transport.MSG_ID.fullmatch(mid)
            or key.get("fromMe") is not True or transport.numero_entrada(key) != reserva.destino
            or resposta.get("messageType") != kind or not isinstance(msg, dict)
            or not isinstance(msg.get(kind), dict)):
        raise AnexoErro("Aceite do anexo não confirmado.")
    return mid
