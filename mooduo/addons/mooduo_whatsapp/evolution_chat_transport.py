"""Strict transport for the isolated, manual Evolution Chat pilot.

No bulk/list-all calls, redirects, logs, simulation or automatic retries. A non-conforming
provider acknowledgement is uncertain, not delivered. This is separate from the older
notification adapter because its response and key-handling contract are less strict.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .cloud_api import WhatsAppErro, envio_real

LIMITE = 65536
TIMEOUT = 12
INSTANCIA = re.compile(r"[A-Za-z0-9_-]{1,80}")
PROVIDER_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
JID = re.compile(r"([1-9][0-9]{6,14})@s\.whatsapp\.net")
# A device suffix is part of the transport JID, not the phone number.
PN_JID = re.compile(r"([1-9][0-9]{6,14})(?::[0-9]{1,5})?@s\.whatsapp\.net")
LID_JID = re.compile(r"[1-9][0-9]{5,23}(?::[0-9]{1,5})?@lid")
MSG_ID = re.compile(r"[A-Za-z0-9_-]{1,256}")


class ContratoErro(WhatsAppErro):
    """Safe message; never carry provider response, URL query, key or contact."""


class SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(url: str) -> str:
    try:
        partes = urllib.parse.urlsplit(url.strip().rstrip("/"))
        if (partes.scheme != "https" or not partes.hostname or partes.username or partes.password
                or partes.path or partes.query or partes.fragment or partes.port not in (None, 443)
                or not re.fullmatch(r"[A-Za-z0-9.-]+", partes.hostname)):
            raise ValueError()
        return "https://" + partes.hostname.lower()
    except (AttributeError, ValueError):
        raise ContratoErro("Endereço Evolution inválido para o Chat.", permanente=True) from None


def _json(method: str, url: str, key: str, body=None, *, abrir=None, limite=LIMITE):
    if not isinstance(key, str) or not key or len(key) > 4096 or any(ord(c) < 32 for c in key):
        raise ContratoErro("Credencial Evolution indisponível.", permanente=True)
    if abrir is None:
        # No proxy configured via ambient environment, no redirect to another server.
        abrir = urllib.request.build_opener(urllib.request.ProxyHandler({}), SemRedirect()).open
    req = urllib.request.Request(url, method=method, headers={"apikey": key, "Content-Type": "application/json"},
                                 data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None)
    try:
        with abrir(req, timeout=TIMEOUT) as response:
            if response.status not in (200, 201):
                raise ContratoErro("Resposta Evolution não confirmada.")
            data = response.read(limite + 1)
        if len(data) > limite:
            raise ContratoErro("Resposta Evolution não confirmada.")
        return json.loads(data)
    except Exception:  # noqa: BLE001 — fail closed; do not return URL, provider body or key
        raise ContratoErro("Resposta Evolution não confirmada.") from None


def _digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Identidade:
    origin: str
    instancia: str
    provider_id: str
    owner_ref: str
    conta_ref: str


def verificar(url: str, chave: str, instancia: str, *, abrir=None) -> Identidade:
    """Fetch exactly the configured instance and require an open, single-account result."""
    base = origin(url)
    if not isinstance(instancia, str) or not INSTANCIA.fullmatch(instancia):
        raise ContratoErro("Instância Evolution inválida.", permanente=True)
    r = _json("GET", base + "/instance/fetchInstances?" + urllib.parse.urlencode({"instanceName": instancia}),
              chave, abrir=abrir)
    if not isinstance(r, list) or len(r) != 1 or not isinstance(r[0], dict):
        raise ContratoErro("Não foi possível confirmar a conta Evolution.")
    row = r[0]
    # v2 fetchInstances format: flat list; intentionally reject unknown response shapes.
    provider_id, owner = row.get("id"), _pn_canonico(row.get("ownerJid"))
    if (row.get("name") != instancia or row.get("connectionStatus") != "open"
            or not isinstance(provider_id, str) or not PROVIDER_ID.fullmatch(provider_id)
            or owner is None):
        raise ContratoErro("A identidade da conta Evolution não está confirmada.")
    owner_ref = _digest(owner)
    return Identidade(base, instancia, provider_id, owner_ref, _digest(base, instancia, provider_id, owner))


def _pn_canonico(jid) -> str | None:
    match = PN_JID.fullmatch(jid) if isinstance(jid, str) else None
    return match[1] + "@s.whatsapp.net" if match else None


def owner_ref(jid: str) -> str | None:
    canonico = _pn_canonico(jid)
    return _digest(canonico) if canonico else None


def numero_entrada(key: dict) -> str | None:
    """Resolve only an individual PN from the authenticated Evolution message key.

    Baileys v7 supplies remoteJidAlt for a direct message whose main address is
    an LID. The LID itself is NOT a telephone. Never use participant/participantAlt
    or infer a number from a group, a malformed address or conflicting PNs.
    """
    if not isinstance(key, dict):
        return None
    primary, alternative = key.get("remoteJid"), key.get("remoteJidAlt")
    pn = _pn_canonico(primary)
    alt_pn = _pn_canonico(alternative)
    primary_lid = isinstance(primary, str) and LID_JID.fullmatch(primary)
    alt_lid = isinstance(alternative, str) and LID_JID.fullmatch(alternative)
    if pn:
        if (alt_pn and pn != alt_pn) or (alternative not in (None, "") and not alt_pn and not alt_lid):
            return None
        return pn.split("@", 1)[0]
    if primary_lid and alt_pn:
        return alt_pn.split("@", 1)[0]
    return None


def enviar(identidade: Identidade, chave: str, numero: str, texto: str, *, abrir=None) -> str:
    """One POST only. Accept only an explicit provider id for the intended individual JID."""
    if not envio_real():
        raise ContratoErro("Envio manual indisponível.", permanente=True)
    if (not isinstance(numero, str) or not JID.fullmatch(numero + "@s.whatsapp.net")
            or not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 4096
            or not INSTANCIA.fullmatch(identidade.instancia)):
        raise ContratoErro("Mensagem inválida.", permanente=True)
    # Never renormalize: the durable reservation contains the canonical exact destination.
    r = _json("POST", origin(identidade.origin) + "/message/sendText/" + identidade.instancia,
              chave, {"number": numero, "text": texto}, abrir=abrir)
    k = r.get("key") if isinstance(r, dict) else None
    mid = k.get("id") if isinstance(k, dict) else None
    if (not isinstance(mid, str) or not MSG_ID.fullmatch(mid) or k.get("fromMe") is not True
            or numero_entrada(k) != numero):
        raise ContratoErro("Resposta Evolution não confirmada.")
    return mid


def configurar_recebimento(identidade, chave, destino, segredo, *, abrir=None, midia=False, recibos=False):
    """Single isolated hook; verify exact configuration before overwriting anything.
    The caller supplies a callback derived only from a pinned deployment origin.
    """
    base = origin(identidade.origin)
    inst = identidade.instancia
    if not INSTANCIA.fullmatch(inst) or not re.fullmatch(r"[0-9a-f]{64}", segredo):
        raise ContratoErro("Configuração de recebimento inválida.")
    headers = {"x-mooduo-segredo": segredo}
    events = ["MESSAGES_UPSERT", "MESSAGES_UPDATE"] if recibos is True else ["MESSAGES_UPSERT"]
    # Evolution v2.3.8 SET consumes DTO byEvents/base64; FIND returns webhookByEvents/webhookBase64.
    data = {"enabled": True, "url": destino, "byEvents": False, "base64": midia is True,
            "events": events, "headers": headers}
    find = base + "/webhook/find/" + inst

    def confirmado(row, *, base64_esperado=midia is True, eventos_esperados=events):
        return (isinstance(row, dict) and row.get("enabled") is True
                and row.get("url") == destino and row.get("webhookByEvents") is False
                and row.get("webhookBase64") is base64_esperado and row.get("events") == eventos_esperados
                and row.get("headers") == headers)

    existente = _json("GET", find, chave, abrir=abrir)
    if confirmado(existente):
        return
    # Explicitly enable base64 only when this exact authenticated hook is already
    # ours; never replace a different URL, secret, event set or enabled status.
    upgrade = midia is True and confirmado(existente, base64_esperado=False)
    if recibos is True:
        # Explicit admin activation of the exact existing own hook only. Retain
        # enabled base64, and never remove an event or accept foreign headers.
        upgrade = upgrade or confirmado(existente, eventos_esperados=["MESSAGES_UPSERT"])
        upgrade = upgrade or (midia is True and confirmado(
            existente, base64_esperado=False, eventos_esperados=["MESSAGES_UPSERT"]))
    if existente is not None and not upgrade:
        # Never take over an existing active or previously configured webhook.
        if (not isinstance(existente, dict) or existente.get("url") not in (None, "")
                or existente.get("enabled") is not False or existente.get("events") not in (None, [])
                or existente.get("headers") not in (None, {})):
            raise ContratoErro("Já existe outro recebimento configurado. Revise a instância antes de continuar.")
    _json("POST", base + "/webhook/set/" + inst, chave, {"webhook": data}, abrir=abrir)
    if not confirmado(_json("GET", find, chave, abrir=abrir)):
        raise ContratoErro("O servidor Evolution não confirmou o recebimento. Revise a instância.")
