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
JID = re.compile(r"([1-9][0-9]{11,14})@s\.whatsapp\.net")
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


def _json(method: str, url: str, key: str, body=None, *, abrir=None):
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
            data = response.read(LIMITE + 1)
        if len(data) > LIMITE:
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
    provider_id, owner = row.get("id"), row.get("ownerJid")
    if (row.get("name") != instancia or row.get("connectionStatus") != "open"
            or not isinstance(provider_id, str) or not PROVIDER_ID.fullmatch(provider_id)
            or not isinstance(owner, str) or not JID.fullmatch(owner)):
        raise ContratoErro("A identidade da conta Evolution não está confirmada.")
    owner_ref = _digest(owner)
    return Identidade(base, instancia, provider_id, owner_ref, _digest(base, instancia, provider_id, owner))


def owner_ref(jid: str) -> str | None:
    return _digest(jid) if isinstance(jid, str) and JID.fullmatch(jid) else None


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
            or k.get("remoteJid") != numero + "@s.whatsapp.net"):
        raise ContratoErro("Resposta Evolution não confirmada.")
    return mid
