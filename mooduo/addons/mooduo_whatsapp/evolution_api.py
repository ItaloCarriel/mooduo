"""Adaptador da Evolution API (WhatsApp como dispositivo vinculado, via Baileys).

A empresa usa o número que já tem: a instância entra como um dispositivo conectado, igual ao
WhatsApp Web, e o celular continua funcionando normalmente. Não é a API oficial da Meta — o
número pode ser restringido se houver abuso; o aviso fica na tela de configuração e o estudo em
``docs/integracoes/WHATSAPP_EVOLUTION_API.md``.

Endpoints usados (Evolution API v2): ``POST /instance/create``, ``GET /instance/connect/{i}``
(QR Code), ``GET /instance/connectionState/{i}``, ``POST /message/sendText/{i}``,
``POST /webhook/set/{i}`` e ``DELETE /instance/logout/{i}``. Toda chamada leva ``apikey``.

Mesma trava do envio pela Meta: sem ``MOODUO_WHATSAPP_ENVIO_REAL=1`` nada sai para o servidor
Evolution; o envio é simulado (id ``teste-``). Nunca registra a chave nem o corpo da resposta.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .cloud_api import WhatsAppErro, envio_real, normalizar_numero  # noqa: F401  (reexporta p/ quem chama)

log = logging.getLogger("mooduo.whatsapp.evolution")
TIMEOUT = 20


def normalizar_url(url: str | None) -> str:
    """Endereço do servidor Evolution, sem barra no fim. Exige https (http só em localhost)."""
    u = (url or "").strip().rstrip("/")
    if not u:
        raise WhatsAppErro("Informe o endereço do servidor Evolution em Configurações › WhatsApp.",
                           permanente=True)
    partes = urllib.parse.urlsplit(u)
    local = partes.hostname in ("localhost", "127.0.0.1", "::1")
    if partes.scheme not in ("https", "http") or not partes.hostname or (partes.scheme == "http" and not local):
        raise WhatsAppErro("Endereço do servidor Evolution inválido: use https://seu-servidor (http só em localhost).",
                           permanente=True)
    return u


def normalizar_instancia(instancia: str | None) -> str:
    i = (instancia or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", i):
        raise WhatsAppErro("Nome da instância inválido: use letras, números, hífen ou sublinhado, sem espaços.",
                           permanente=True)
    return i


def _chamar(metodo: str, url: str, chave: str, corpo: dict | None = None, *, abrir=urllib.request.urlopen) -> dict:
    if not chave:
        raise WhatsAppErro("Falta a chave da Evolution API em Configurações › WhatsApp.", permanente=True)
    req = urllib.request.Request(
        url, method=metodo,
        data=json.dumps(corpo).encode("utf-8") if corpo is not None else None,
        headers={"Content-Type": "application/json", "apikey": chave})
    try:
        with abrir(req, timeout=TIMEOUT) as resp:
            dados = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        try:
            exc.read()
        except Exception:  # noqa: BLE001
            pass
        if exc.code in (401, 403):
            raise WhatsAppErro("O servidor Evolution recusou a chave. Confira a chave em Configurações › WhatsApp.",
                               permanente=True, codigo=exc.code) from None
        if exc.code == 404:
            raise WhatsAppErro("O servidor Evolution não encontrou a instância. Crie/conecte a instância na tela do "
                               "WhatsApp › Evolution API.", permanente=True, codigo=404) from None
        raise WhatsAppErro(f"O servidor Evolution recusou o pedido ({exc.code}).",
                           permanente=exc.code < 500 and exc.code != 429, codigo=exc.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WhatsAppErro(f"Sem conexão com o servidor Evolution: {getattr(exc, 'reason', exc)}") from None
    if status >= 300:
        raise WhatsAppErro(f"O servidor Evolution recusou o pedido ({status}).", permanente=status < 500)
    try:
        resposta = json.loads((dados or b"{}").decode("utf-8", "replace"))
    except ValueError:
        resposta = {}
    return resposta if isinstance(resposta, dict) else {"resposta": resposta}


def _base(url: str, instancia: str) -> tuple[str, str]:
    return normalizar_url(url), urllib.parse.quote(normalizar_instancia(instancia), safe="")


def criar_instancia(url: str, chave: str, instancia: str, numero: str = "", *, abrir=urllib.request.urlopen) -> dict:
    """Cria a instância (Baileys) já pedindo o QR Code. Se já existir, o servidor devolve erro e quem chama conecta."""
    base, inst = _base(url, instancia)
    corpo: dict = {"instanceName": normalizar_instancia(instancia), "integration": "WHATSAPP-BAILEYS",
                   "qrcode": True}
    if numero:
        corpo["number"] = normalizar_numero(numero)
    return _chamar("POST", f"{base}/instance/create", chave, corpo, abrir=abrir)


def conectar(url: str, chave: str, instancia: str, numero: str = "", *, abrir=urllib.request.urlopen) -> dict:
    """QR Code (base64) e/ou código de pareamento para ler no celular. Cria a instância se ela ainda não existir."""
    base, inst = _base(url, instancia)
    consulta = f"?number={normalizar_numero(numero)}" if numero else ""
    try:
        return _chamar("GET", f"{base}/instance/connect/{inst}{consulta}", chave, abrir=abrir)
    except WhatsAppErro as exc:
        if exc.codigo != 404:
            raise
    criada = criar_instancia(url, chave, instancia, numero, abrir=abrir)
    qr = criada.get("qrcode") if isinstance(criada.get("qrcode"), dict) else {}
    if qr.get("base64") or qr.get("pairingCode"):
        return qr
    return _chamar("GET", f"{base}/instance/connect/{inst}{consulta}", chave, abrir=abrir)


def estado(url: str, chave: str, instancia: str, *, abrir=urllib.request.urlopen) -> str:
    """Estado da conexão: ``open`` (conectado), ``connecting`` ou ``close``. Instância inexistente → ``close``."""
    base, inst = _base(url, instancia)
    try:
        r = _chamar("GET", f"{base}/instance/connectionState/{inst}", chave, abrir=abrir)
    except WhatsAppErro as exc:
        if exc.codigo == 404:
            return "close"
        raise
    instancia_resp = r.get("instance") if isinstance(r.get("instance"), dict) else {}
    return str(instancia_resp.get("state") or r.get("state") or "close")


def configurar_webhook(url: str, chave: str, instancia: str, destino: str, segredo: str, *,
                       abrir=urllib.request.urlopen) -> dict:
    """Aponta os eventos da instância para a central do Mooduo, com o segredo da empresa no cabeçalho."""
    base, inst = _base(url, instancia)
    corpo = {"enabled": True, "url": destino, "webhookByEvents": False, "webhookBase64": False,
             "events": ["MESSAGES_UPSERT", "MESSAGES_UPDATE", "CONNECTION_UPDATE", "QRCODE_UPDATED"],
             "headers": {"x-mooduo-segredo": segredo}}
    return _chamar("POST", f"{base}/webhook/set/{inst}", chave, corpo, abrir=abrir)


def desconectar(url: str, chave: str, instancia: str, *, abrir=urllib.request.urlopen) -> dict:
    base, inst = _base(url, instancia)
    return _chamar("DELETE", f"{base}/instance/logout/{inst}", chave, abrir=abrir)


def enviar_texto(url: str, chave: str, instancia: str, numero: str, texto: str, *,
                 abrir=urllib.request.urlopen) -> dict:
    """Envia texto livre. Devolve ``{"id", "simulado"}`` como o adaptador da Meta."""
    numero = normalizar_numero(numero)
    if not envio_real():
        falso = "teste-" + uuid.uuid4().hex
        log.info("whatsapp evolution simulado (MOODUO_WHATSAPP_ENVIO_REAL desligado): id=%s", falso)
        return {"id": falso, "simulado": True}
    base, inst = _base(url, instancia)
    r = _chamar("POST", f"{base}/message/sendText/{inst}", chave,
                {"number": numero, "text": texto}, abrir=abrir)
    chave_msg = r.get("key") if isinstance(r.get("key"), dict) else {}
    msg_id = chave_msg.get("id") or r.get("id")
    if not msg_id:
        raise WhatsAppErro("O servidor Evolution aceitou o pedido, mas não devolveu o id da mensagem.")
    return {"id": str(msg_id), "simulado": False}
