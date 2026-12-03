"""Envio automático das mensagens ao cliente: WhatsApp (Evolution API) e e-mail (SMTP).

Nada sai sem a empresa ligar o canal em Configurações › Serviços e preencher o acesso. O agendador do servidor chama
``tick_envio`` a cada volta; cada mensagem tem até ``MAX_TENTATIVAS`` tentativas e o último erro fica gravado nela.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request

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


def base_publica(env, base: str = "") -> str:
    """Endereço dos links para a cliente: o do serviço (Configurações › Serviços), o geral (Configurações › Geral), o de
    ``MOODUO_URL_PUBLICA`` ou, sem nenhum, ``base`` (o endereço em que a tela foi aberta)."""
    from ..mooduo_settings.models import endereco_publico

    return endereco_publico(env, "servicos.url_publica", base=base)[0]


def canais_ligados(env) -> set[str]:
    out = set()
    if _cfg(env, "envio_whatsapp", False) and _cfg(env, "wa_url") and _cfg(env, "wa_instancia") and _cfg(env, "wa_chave"):
        out.add("whatsapp")
    if _cfg(env, "envio_email", False):
        c = _config_email(env)
        if c.get("host") and c.get("remetente"):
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
    """Envio direto (texto simples) pelo transporte único do módulo E-mail (``mooduo_email.transporte``).

    Trava: sem ``MOODUO_EMAIL_ENVIO_REAL=1``, sai pelo servidor padrão da instalação (que em teste só captura),
    nunca pelo SMTP configurado aqui.
    """
    from email.utils import parseaddr

    from ..mooduo_email import transporte as T

    if "@" not in (destino or ""):
        raise EnvioErro("O cliente não tem e-mail.")
    nome, email = parseaddr(cfg.get("remetente") or "")
    c = {"host": cfg.get("host"), "porta": int(cfg.get("porta") or 587), "seguranca": (cfg.get("seguranca") or "starttls"),
         "verificar_tls": cfg.get("verificar_tls", True), "usuario": cfg.get("usuario"), "senha": cfg.get("senha"),
         "remetente_email": email or cfg.get("remetente") or "", "remetente_nome": nome or None}
    if smtp_cls is None and not T.envio_real():
        padrao = T.config_padrao()
        if not padrao:
            raise EnvioErro("O envio real de e-mail está desligado nesta instalação e não há servidor de teste.")
        c = {**padrao, "remetente_nome": c["remetente_nome"] or padrao.get("remetente_nome")}
    msg = T.montar(c, para=[destino], assunto=assunto or "Mensagem da sua OS", texto=texto)
    try:
        T.enviar(c, msg, [destino], smtp_cls=smtp_cls)
    except T.TransporteErro as exc:
        raise EnvioErro(str(exc)) from None


# ------------------------------------------------------------------ fila
def _config_email(env) -> dict:
    """SMTP preenchido aqui (Configurações › Serviços, modo antigo) ou, em branco, o do módulo E-mail."""
    if _cfg(env, "smtp_host"):
        return {"host": _cfg(env, "smtp_host"), "porta": _cfg(env, "smtp_porta", 587),
                "usuario": _cfg(env, "smtp_usuario"), "senha": _cfg(env, "smtp_senha"),
                "remetente": _cfg(env, "smtp_remetente"), "seguranca": _cfg(env, "smtp_seguranca", "starttls")}
    return _config_do_modulo_email(env)


def _config_do_modulo_email(env) -> dict:
    from email.utils import formataddr

    try:
        if "email.servidor" not in env:
            return {}
        from ..mooduo_email import servico as EM

        c = EM.config_envio(env)
    except Exception:  # noqa: BLE001 — sem servidor nenhum: o canal fica desligado
        return {}
    return {"host": c["host"], "porta": c["porta"], "usuario": c.get("usuario"), "senha": c.get("senha"),
            "remetente": formataddr((c.get("remetente_nome") or "", c["remetente_email"])),
            "seguranca": c.get("seguranca"), "verificar_tls": c.get("verificar_tls", True), "fila_email": True}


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
        elif not _cfg(env, "smtp_host") and smtp_cls is None and "email.mensagem" in env:
            # sem SMTP próprio aqui: entra na fila única de e-mail (novas tentativas e log em Configurações › E-mail)
            from ..mooduo_email import servico as EM

            try:
                EM.enviar_email(env, n.destino or "", assunto=n.assunto or "Mensagem", texto=texto,
                                origem=("svc.notificacao", n.id))
            except EM.EmailErro as exc:
                raise EnvioErro(str(exc)) from None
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
    base = base_publica(env)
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
