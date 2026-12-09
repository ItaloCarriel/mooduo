"""Diagnóstico da conexão oficial, separado de envio e de Cadastro Incorporado."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from . import cloud_api as CA
from . import credenciais as CR
from . import envio_wa as WA

_ID = re.compile(r"[0-9]{1,40}")
LIMITE_RESPOSTA = 64 * 1024


class _SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _abrir(req, *, timeout):
    return urllib.request.build_opener(_SemRedirecionamento()).open(req, timeout=timeout)


def _id(valor) -> str:
    dado = str(valor or "").strip()
    return dado if _ID.fullmatch(dado) else ""


def _versao(valor) -> str | None:
    try:
        return CA.normalizar_versao(valor)
    except CA.WhatsAppErro:
        return None


def config(env) -> dict:
    """Estado renderizável: nunca inclui token, chaves, IDs ou resposta bruta da Meta."""
    return {
        "central": CA.eh_central(),
        "envio_real": CA.envio_real(),
        "envio_empresa": bool(WA._cfg(env, "envio_whatsapp", False)),
        "tem_waba": bool(_id(WA._cfg(env, "wa_waba_id"))),
        "tem_numero": bool(_id(WA._cfg(env, "wa_phone_number_id"))),
        "tem_token": CR.token_definido(env),
        "versao": _versao(WA._cfg(env, "wa_api_versao")),
        "webhook_configurado": all(bool((os.getenv(k) or "").strip())
                                   for k in ("MOODUO_WA_APP_SECRET", "MOODUO_WA_VERIFY_TOKEN")),
    }


def consultar_conta(waba: str, token: str, versao: str, *, abrir=None) -> str:
    """Consulta somente a WABA (GET); não assina webhook, conecta números nem envia mensagens."""
    if not _id(waba) or not token or not _versao(versao):
        return "incompleto"
    req = urllib.request.Request(
        f"{CA.GRAPH_HOST}/{CA.normalizar_versao(versao)}/{_id(waba)}?fields=id%2Chealth_status", method="GET",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with (abrir or _abrir)(req, timeout=8) as resp:
            dados = resp.read(LIMITE_RESPOSTA + 1)
        if len(dados) > LIMITE_RESPOSTA:
            return "inconclusivo"
        obj = json.loads(dados)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403, 404):
            return "recusado"
        if exc.code == 429 or exc.code >= 500:
            return "indisponivel"
        return "inconclusivo"
    except (OSError, ValueError):
        return "indisponivel"
    if not isinstance(obj, dict) or str(obj.get("id")) != _id(waba):
        return "inconclusivo"
    saude = obj.get("health_status")
    estado = saude.get("can_send_message") if isinstance(saude, dict) else None
    if estado in ("BLOCKED", "LIMITED"):
        return "restricao"
    if estado == "AVAILABLE":
        return "conta_disponivel"
    return "conta_localizada"


def diagnosticar(env) -> str:
    """Só a central consulta a Graph, usando a credencial da empresa ativa."""
    if not CA.eh_central():
        return "fora_central"
    waba = WA._cfg(env, "wa_waba_id")
    versao = _versao(WA._cfg(env, "wa_api_versao"))
    token = CR.token(env)
    if not _id(waba) or not token or not versao:
        return "incompleto"
    return consultar_conta(waba, token, versao)
