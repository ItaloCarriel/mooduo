"""Adaptador da WhatsApp Cloud API (API oficial da Meta).

``POST https://graph.facebook.com/{versao}/{phone_number_id}/messages`` com ``Authorization: Bearer <token>``.

* Texto livre (``type: text``) só dentro da janela de 24 h desde a última mensagem do cliente.
* Fora da janela, só modelo aprovado (``type: template``).
* A versão da Graph API vem da configuração ``servicos.wa_api_versao``; o padrão do módulo é ``v27.0`` (versão atual
  em 07/12/2026 segundo https://developers.facebook.com/docs/graph-api/changelog).

Trava de envio real: sem ``MOODUO_WHATSAPP_ENVIO_REAL=1`` nada sai para a Meta. O envio é simulado e devolve um id
``teste-…``, para o fluxo inteiro (fila, tentativas, webhook) poder ser testado.

Nunca registra token, cabeçalho Authorization nem o corpo da resposta em log.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
import uuid

log = logging.getLogger("mooduo.whatsapp.cloud_api")

GRAPH_HOST = "https://graph.facebook.com"
VERSAO_PADRAO = "v27.0"
TIMEOUT = 15

# Códigos de erro da Meta que costumam ser passageiros (limite de chamadas, instabilidade): vale tentar de novo.
CODIGOS_PASSAGEIROS = {1, 2, 4, 80007, 130429, 131000, 131016, 131048, 131056}
# Códigos permanentes conhecidos, com mensagem em pt-BR.
MENSAGENS_META = {
    0: "A Meta recusou a autenticação. Confira o token de acesso em Configurações › WhatsApp.",
    3: "O app da Meta não tem permissão para esta chamada. Confira as permissões do token.",
    10: "O app da Meta não tem permissão para esta chamada. Confira as permissões do token.",
    100: "A Meta recusou os dados enviados (parâmetro inválido). Confira o ID do número e o modelo.",
    190: "O token de acesso da Meta é inválido ou venceu. Gere um token novo do usuário do sistema.",
    131005: "Acesso negado pela Meta. Confira as permissões do token de acesso.",
    131008: "Faltou um dado obrigatório na mensagem para a Meta.",
    131009: "A Meta recusou um valor da mensagem (parâmetro inválido).",
    131021: "O número de destino é o mesmo número que envia.",
    131026: "A mensagem não pôde ser entregue: o número não tem WhatsApp ou não pode receber.",
    131047: "Passaram mais de 24 h desde a última mensagem do cliente: a Meta só aceita modelo aprovado.",
    131049: "A Meta não entregou para proteger a experiência do cliente (limite de mensagens de marketing).",
    131051: "Tipo de mensagem não aceito pela Meta.",
    131053: "A Meta recusou a mídia da mensagem.",
    132000: "O número de variáveis não bate com o modelo aprovado na Meta.",
    132001: "O modelo não existe nesse idioma ou ainda não foi aprovado na Meta.",
    132005: "O texto das variáveis passou do tamanho aceito pelo modelo.",
    132007: "O modelo foi recusado pela política de formato da Meta.",
    132012: "O formato das variáveis não bate com o modelo aprovado na Meta.",
    132015: "O modelo está pausado na Meta por baixa qualidade.",
    132016: "O modelo foi desativado na Meta por baixa qualidade.",
    133010: "O número de envio não está registrado na Cloud API.",
}


class WhatsAppErro(Exception):
    """Falha no envio. ``permanente`` = tentar de novo não adianta (erro 4xx que não é limite de chamadas)."""

    def __init__(self, mensagem: str, *, permanente: bool = False, codigo: int | None = None,
                 conta_tentativa: bool = True):
        super().__init__(mensagem)
        self.permanente = permanente
        self.codigo = codigo
        self.conta_tentativa = conta_tentativa   # False: configuração que falta (ex.: modelo); não gasta as 3 tentativas


def envio_real() -> bool:
    return (os.getenv("MOODUO_WHATSAPP_ENVIO_REAL") or "0").strip().lower() in ("1", "true", "sim", "yes")


def eh_central() -> bool:
    """Esta instalação é a central (onde ficam o token e o webhook)? Trava simples: ``MOODUO_WA_CENTRAL=1``."""
    return (os.getenv("MOODUO_WA_CENTRAL") or "0").strip().lower() in ("1", "true", "sim", "yes")


def normalizar_numero(numero: str) -> str:
    """Só dígitos, com o 55 do Brasil na frente quando vier só DDD + número (10 ou 11 dígitos)."""
    digitos = re.sub(r"\D", "", numero or "")
    if not digitos:
        raise WhatsAppErro("O cliente não tem telefone.", permanente=True)
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if len(digitos) < 12 or len(digitos) > 15:
        raise WhatsAppErro("O telefone do cliente não parece um número de WhatsApp válido.", permanente=True)
    return digitos


def normalizar_versao(versao: str | None) -> str:
    v = (versao or "").strip().lower()
    if not v:
        return VERSAO_PADRAO
    if not v.startswith("v"):
        v = "v" + v
    if not re.fullmatch(r"v\d+\.\d+", v):
        raise WhatsAppErro(f"Versão da Graph API inválida: use algo como {VERSAO_PADRAO}.", permanente=True)
    return v


def montar_texto(para: str, texto: str) -> dict:
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": para, "type": "text",
            "text": {"preview_url": False, "body": texto}}


def montar_modelo(para: str, nome: str, idioma: str, parametros: list[str] | None = None) -> dict:
    modelo: dict = {"name": nome, "language": {"code": idioma or "pt_BR"}}
    if parametros:
        modelo["components"] = [{"type": "body",
                                 "parameters": [{"type": "text", "text": str(p)} for p in parametros]}]
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": para, "type": "template",
            "template": modelo}


def _erro_da_meta(status: int, corpo: bytes) -> WhatsAppErro:
    codigo = sub = None
    detalhe = ""
    try:
        err = (json.loads(corpo.decode("utf-8", "replace")) or {}).get("error") or {}
        codigo = err.get("code")
        sub = err.get("error_subcode")
        detalhe = str((err.get("error_data") or {}).get("details") or err.get("message") or "")[:160]
    except (ValueError, AttributeError):
        pass
    passageiro = status == 429 or status >= 500 or codigo in CODIGOS_PASSAGEIROS
    if codigo in MENSAGENS_META:
        msg = MENSAGENS_META[codigo]
    elif status in (401, 403):
        msg = "A Meta recusou o acesso. Confira o token de acesso em Configurações › WhatsApp."
    elif status == 404:
        msg = "A Meta não encontrou o número de envio. Confira o ID do número (phone_number_id)."
    elif status == 429:
        msg = "A Meta pediu para esperar (limite de chamadas). O envio será tentado de novo."
    elif status >= 500:
        msg = f"A Meta está indisponível agora ({status}). O envio será tentado de novo."
    else:
        msg = f"A Meta recusou o envio ({status})."
    if detalhe and codigo not in MENSAGENS_META:
        msg = f"{msg} Detalhe: {detalhe}"
    return WhatsAppErro(msg, permanente=not passageiro, codigo=codigo if isinstance(codigo, int) else sub)



def simular_envio(phone_number_id: str, corpo: dict) -> dict:
    """Simulação explícita do adaptador: não abre rede nem recebe token."""
    if not re.fullmatch(r"[0-9]{1,40}", phone_number_id):
        raise WhatsAppErro("ID do número inválido para simular.", permanente=True)
    falso = "teste-" + uuid.uuid4().hex
    log.info("whatsapp chat simulado: tipo=%s", corpo.get("type"))
    return {"id": falso, "simulado": True}


def chamar(phone_number_id: str, token: str, corpo: dict, *, versao: str | None = None,
           abrir=urllib.request.urlopen) -> dict:
    """Faz a chamada (ou simula, com a trava desligada). Devolve ``{"id": wamid, "simulado": bool}``."""
    versao = normalizar_versao(versao)
    if not envio_real():
        falso = "teste-" + uuid.uuid4().hex
        log.info("whatsapp simulado (MOODUO_WHATSAPP_ENVIO_REAL desligado): tipo=%s id=%s", corpo.get("type"), falso)
        return {"id": falso, "simulado": True}
    if not phone_number_id or not token:
        raise WhatsAppErro("Falta o ID do número ou o token de acesso em Configurações › WhatsApp.", permanente=True)
    req = urllib.request.Request(
        f"{GRAPH_HOST}/{versao}/{phone_number_id}/messages", method="POST",
        data=json.dumps(corpo).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with abrir(req, timeout=TIMEOUT) as resp:
            dados = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        try:
            corpo_erro = exc.read() or b""
        except Exception:  # noqa: BLE001
            corpo_erro = b""
        raise _erro_da_meta(exc.code, corpo_erro) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WhatsAppErro(f"Sem conexão com a Meta: {getattr(exc, 'reason', exc)}") from None
    if status >= 300:
        raise _erro_da_meta(status, dados or b"")
    try:
        resposta = json.loads((dados or b"{}").decode("utf-8", "replace"))
    except ValueError:
        resposta = {}
    msgs = resposta.get("messages") if isinstance(resposta, dict) else None
    wamid = (msgs[0] or {}).get("id") if msgs else None
    if not wamid:
        raise WhatsAppErro("A Meta aceitou o pedido, mas não devolveu o id da mensagem.")
    return {"id": wamid, "simulado": False}
