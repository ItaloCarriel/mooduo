"""Envio automático das mensagens ao cliente: WhatsApp (Evolution API) e e-mail (SMTP).

Nada sai sem a empresa ligar o canal em Configurações › Serviços e preencher o acesso. O agendador do servidor chama
``tick_envio`` a cada volta; cada mensagem tem até ``MAX_TENTATIVAS`` tentativas e o último erro fica gravado nela.
"""

from __future__ import annotations

import json
import logging
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage

from mooduo import clock
from mooduo.orm import Filter

from ..mooduo_settings.models import get_value
from . import mensagens as MS

log = logging.getLogger("mooduo.servico.envio")
MAX_TENTATIVAS = 3
LOTE = 20


class EnvioErro(Exception):
    pass


def _cfg(env, chave: str, padrao=None):
    try:
        v = get_value(env, "servicos." + chave)
    except Exception:  # noqa: BLE001
        return padrao
    return padrao if v in (None, "") else v


def canais_ligados(env) -> set[str]:
    out = set()
    if _cfg(env, "envio_whatsapp", False) and _cfg(env, "wa_url") and _cfg(env, "wa_instancia") and _cfg(env, "wa_chave"):
        out.add("whatsapp")
    if _cfg(env, "envio_email", False) and _cfg(env, "smtp_host") and _cfg(env, "smtp_remetente"):
        out.add("email")
    return out


# ------------------------------------------------------------------ transporte
def enviar_whatsapp(url: str, instancia: str, chave: str, numero: str, texto: str, *, abrir=urllib.request.urlopen) -> None:
    """Evolution API: POST {url}/message/sendText/{instancia} com a chave no cabeçalho ``apikey``."""
    digitos = re.sub(r"\D", "", numero or "")
    if not digitos:
        raise EnvioErro("O cliente não tem telefone.")
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    req = urllib.request.Request(
        f"{url.rstrip('/')}/message/sendText/{instancia}", method="POST",
        data=json.dumps({"number": digitos, "text": texto}).encode(),
        headers={"Content-Type": "application/json", "apikey": chave})
    try:
        with abrir(req, timeout=15) as resp:
            if resp.status >= 300:
                raise EnvioErro(f"WhatsApp respondeu {resp.status}.")
    except urllib.error.HTTPError as exc:
        raise EnvioErro(f"WhatsApp recusou o envio ({exc.code}).") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EnvioErro(f"Sem conexão com o WhatsApp: {getattr(exc, 'reason', exc)}") from None


def enviar_email(cfg: dict, destino: str, assunto: str, texto: str, *, smtp_cls=None) -> None:
    if "@" not in (destino or ""):
        raise EnvioErro("O cliente não tem e-mail.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["remetente"], destino, assunto or "Mensagem da sua OS"
    msg.set_content(texto)
    seg = (cfg.get("seguranca") or "starttls").lower()
    try:
        if seg == "ssl":
            servidor = (smtp_cls or smtplib.SMTP_SSL)(cfg["host"], int(cfg["porta"]), timeout=20,
                                                      context=ssl.create_default_context())
        else:
            servidor = (smtp_cls or smtplib.SMTP)(cfg["host"], int(cfg["porta"]), timeout=20)
        with servidor as s:
            if seg == "starttls":
                s.starttls(context=ssl.create_default_context())
            if cfg.get("usuario"):
                s.login(cfg["usuario"], cfg.get("senha") or "")
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise EnvioErro("O servidor de e-mail recusou o usuário ou a senha.") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise EnvioErro(f"Falha ao enviar o e-mail: {exc}") from None


# ------------------------------------------------------------------ fila
def _config_email(env) -> dict:
    return {"host": _cfg(env, "smtp_host"), "porta": _cfg(env, "smtp_porta", 587), "usuario": _cfg(env, "smtp_usuario"),
            "senha": _cfg(env, "smtp_senha"), "remetente": _cfg(env, "smtp_remetente"),
            "seguranca": _cfg(env, "smtp_seguranca", "starttls")}


def enviar_uma(env, n, base: str, *, abrir=urllib.request.urlopen, smtp_cls=None) -> bool:
    """Tenta enviar a mensagem pelo canal dela. Devolve True se saiu; grava a tentativa e o erro."""
    ligados = canais_ligados(env)
    try:
        if n.canal not in ligados:
            raise EnvioErro("O envio automático deste canal está desligado ou incompleto em Configurações › Serviços.")
        if n.link and not base:
            raise EnvioErro("Informe o endereço público do sistema em Configurações › Serviços para enviar o link.")
        texto = MS.texto_final(n, base)
        if n.canal == "whatsapp":
            enviar_whatsapp(_cfg(env, "wa_url"), _cfg(env, "wa_instancia"), _cfg(env, "wa_chave"), n.destino or "", texto,
                            abrir=abrir)
        else:
            enviar_email(_config_email(env), n.destino or "", n.assunto or "", texto, smtp_cls=smtp_cls)
    except EnvioErro as exc:
        n.write({"tentativas": (n.tentativas or 0) + 1, "erro": str(exc)[:300]})
        return False
    n.write({"estado": "enviada", "enviada_em": clock.now(), "erro": None, "tentativas": (n.tentativas or 0) + 1})
    return True


def enviar_pendentes(env, *, limite: int = LOTE, abrir=urllib.request.urlopen, smtp_cls=None) -> dict:
    """Envia o que está na fila da empresa nos canais ligados. Devolve {enviadas, falhas}."""
    ligados = canais_ligados(env)
    res = {"enviadas": 0, "falhas": 0}
    if not ligados:
        return res
    base = (_cfg(env, "url_publica") or "").strip()
    dom = Filter.and_(Filter.eq("estado", "pendente"), Filter.lt("tentativas", MAX_TENTATIVAS),
                      Filter.in_("canal", sorted(ligados)))
    for n in env["svc.notificacao"].search(dom, order="criada_em, id", limit=limite):
        res["enviadas" if enviar_uma(env, n, base, abrir=abrir, smtp_cls=smtp_cls) else "falhas"] += 1
    return res


def tick_envio() -> None:
    """Chamado pelo agendador do servidor: percorre as empresas e envia as mensagens pendentes."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    for cid in empresas:
        try:
            with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
                if "svc.notificacao" in env and canais_ligados(env):
                    enviar_pendentes(env)
        except Exception:  # noqa: BLE001 — o envio nunca derruba o agendador
            log.exception("envio automático falhou (empresa %s)", cid)
