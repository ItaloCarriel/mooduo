"""Transporte Evolution v2 para a fila de notificações de Serviços."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from ..mooduo_whatsapp import credenciais as CR
from ..mooduo_whatsapp.cloud_api import WhatsAppErro, normalizar_numero


def modulo_instalado(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_whatsapp_evolution'"
                             " AND state = 'installed'").fetchone())


def _cfg(env, chave):
    from ..mooduo_settings.models import get_value

    return get_value(env, "servicos." + chave)


def chave(env):
    if not env.company_id or not CR._tabela_existe(env.conn, "wa_credencial_arquivo"):
        return None
    # Migra apenas o segredo da empresa ativa, sem depender da instalação da Meta.
    row = env.conn.execute("SELECT value FROM settings_value WHERE company_id = %s AND key = %s"
                           " AND deleted_at IS NULL", (env.company_id, CR.CHAVE_EVOLUTION)).fetchone()
    if row and row[0]:
        CR._arquivar_evolution(env.conn, env.company_id, str(row[0]))
        env.conn.execute("UPDATE settings_value SET value = NULL WHERE company_id = %s AND key = %s",
                         (env.company_id, CR.CHAVE_EVOLUTION))
    row = env.conn.execute("SELECT valor_enc FROM wa_credencial_arquivo WHERE company_id = %s AND origem = %s",
                           (env.company_id, CR.CHAVE_EVOLUTION)).fetchone()
    if not row:
        return None
    try:
        return CR.decifrar(row[0])
    except Exception:  # noqa: BLE001 — nunca expor o segredo em erros
        return None


def configurado(env):
    return bool(_cfg(env, "usar_evolution") and _cfg(env, "wa_url") and _cfg(env, "wa_instancia") and chave(env))


class _SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # não encaminhar apikey para outro servidor


def enviar_notificacao(env, n, texto, *, abrir=None):
    if not modulo_instalado(env.conn) or not configurado(env):
        raise WhatsAppErro("Instale e configure o módulo WhatsApp (Evolution API).", conta_tentativa=False)
    numero = normalizar_numero(n.destino or "")
    url = str(_cfg(env, "wa_url") or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise WhatsAppErro("Informe um endereço HTTP ou HTTPS válido para a Evolution.", permanente=True)
    if n.link and "{link}" in (n.texto or ""):
        from ..mooduo_service.envio import base_publica

        if not base_publica(env):
            raise WhatsAppErro("Informe o endereço público em Configurações › Serviços.")
    if os.environ.get("MOODUO_WHATSAPP_ENVIO_REAL") != "1":
        raise WhatsAppErro("O envio real de WhatsApp está desligado nesta instalação.", conta_tentativa=False)
    instancia = urllib.parse.quote(str(_cfg(env, "wa_instancia")), safe="")
    req = urllib.request.Request(url + "/message/sendText/" + instancia,
                                 data=json.dumps({"number": numero, "text": texto}).encode(),
                                 headers={"Content-Type": "application/json", "apikey": chave(env)}, method="POST")
    abrir = abrir or urllib.request.build_opener(_SemRedirecionamento()).open
    # O chamador da fila usa urlopen como padrão; mantenha a proteção contra redirects.
    if abrir is urllib.request.urlopen:
        abrir = urllib.request.build_opener(_SemRedirecionamento()).open
    try:
        with abrir(req, timeout=20) as response:
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise WhatsAppErro(f"Evolution recusou o envio (HTTP {exc.code}). Verifique a instância e a chave.",
                          permanente=exc.code in (400, 401, 403, 404)) from None
    except (OSError, ValueError):
        raise WhatsAppErro("Não foi possível confirmar o envio pela Evolution. Verifique a conexão e a instância.") from None
    key = data.get("key") if isinstance(data, dict) else None
    mid = key.get("id") if isinstance(key, dict) else None
    if not isinstance(mid, str) or not mid:
        raise WhatsAppErro("A Evolution não retornou a identificação da mensagem.")
    return {"id": mid, "simulado": False, "modo": "texto"}
