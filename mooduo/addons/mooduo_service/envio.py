"""Envio automático das mensagens ao cliente: WhatsApp (Meta ou Evolution, módulos opcionais)
e e-mail (SMTP).

Nada sai sem a empresa ligar o canal nas Configurações e preencher o acesso. O agendador do servidor chama
``tick_envio`` a cada volta; cada mensagem tem até ``MAX_TENTATIVAS`` tentativas e o último erro fica gravado nela.
"""

from __future__ import annotations

import logging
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


def whatsapp_automatico_disponivel(env) -> bool:
    """Evolution selecionada: exige seu módulo e configuração. Meta: exige também a central."""
    from ..mooduo_whatsapp_evolution import envio as EVO

    if _cfg(env, "usar_evolution", False):
        return EVO.modulo_instalado(env.conn) and EVO.configurado(env)
    from ..mooduo_whatsapp import envio_wa as WA
    from ..mooduo_whatsapp.cloud_api import eh_central

    if not eh_central() or not WA.modulo_instalado(env.conn):
        return False
    return WA.configurado(env)


def canais_ligados(env) -> set[str]:
    out = set()
    if whatsapp_automatico_disponivel(env):
        out.add("whatsapp")
    if _cfg(env, "envio_email", False):
        c = _config_email(env)
        if c.get("host") and c.get("remetente"):
            out.add("email")
    return out


# ------------------------------------------------------------------ transporte
def enviar_whatsapp(env, n, texto: str, *, abrir=None) -> dict:
    """WhatsApp pela Cloud API oficial da Meta (módulo ``mooduo_whatsapp``). Ou Evolution, quando selecionada pela empresa."""
    from ..mooduo_whatsapp import envio_wa as WA
    from ..mooduo_whatsapp.cloud_api import WhatsAppErro

    try:
        if _cfg(env, "usar_evolution", False):
            from ..mooduo_whatsapp_evolution import envio as EVO

            return EVO.enviar_notificacao(env, n, texto, abrir=abrir)
        return WA.enviar_notificacao(env, n, texto, abrir=abrir)
    except WhatsAppErro as exc:
        erro = EnvioErro(str(exc))
        erro.permanente = exc.permanente
        erro.conta_tentativa = exc.conta_tentativa
        raise erro from None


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
    if n.canal == "whatsapp" and n.canal not in ligados:
        # Sem módulo, fora da central ou sem configuração: fica pendente para o envio manual pelo link wa.me,
        # sem gastar tentativas (a central pode enviar depois, quando a mensagem subir pela sincronização).
        return False
    try:
        if n.canal not in ligados:
            raise EnvioErro("O envio automático deste canal está desligado ou incompleto em Configurações › Serviços.")
        if n.link and not base and n.canal != "whatsapp":
            raise EnvioErro("Informe o endereço público do sistema em Configurações › Serviços para enviar o link.")
        texto = MS.texto_final(n, base)
        if n.canal == "whatsapp":
            enviar_whatsapp(env, n, texto, abrir=abrir)
        elif not _cfg(env, "smtp_host") and smtp_cls is None and "email.mensagem" in env:
            # sem SMTP próprio aqui: entra na fila única de e-mail (novas tentativas e log em Configurações › Comunicação)
            from ..mooduo_email import servico as EM

            try:
                EM.enviar_email(env, n.destino or "", assunto=n.assunto or "Mensagem", texto=texto,
                                origem=("svc.notificacao", n.id))
            except EM.EmailErro as exc:
                raise EnvioErro(str(exc)) from None
        else:
            enviar_email(_config_email(env), n.destino or "", n.assunto or "", texto, smtp_cls=smtp_cls)
    except EnvioErro as exc:
        tentativas = n.tentativas or 0
        if getattr(exc, "conta_tentativa", True):
            tentativas += 1
        if getattr(exc, "permanente", False):
            tentativas = MAX_TENTATIVAS          # erro definitivo da Meta: não adianta tentar de novo
        n.write({"tentativas": tentativas, "erro": str(exc)[:300]})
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


_wa_segredos_migrados = False


def migrar_segredos_whatsapp(conn) -> dict | None:
    """Tira os tokens antigos do WhatsApp de settings_value na primeira volta do agendador (revisão do #222, R-b).

    O instalador só roda migrações .sql, e a migração Python (``credenciais.migrar_segredos_antigos``) antes só rodava
    quando alguém abria Configurações. Aqui ela roda uma vez por processo, logo na primeira volta; é idempotente, então
    vários processos ao mesmo tempo não atrapalham. Sem o módulo ``mooduo_whatsapp`` instalado, não faz nada. Se falhar,
    tenta de novo na volta seguinte. Devolve o resumo (só contagens) ou None quando não rodou.
    """
    global _wa_segredos_migrados
    if _wa_segredos_migrados:
        return None
    from ..mooduo_whatsapp import credenciais as CR
    from ..mooduo_whatsapp import envio_wa as WA

    if not WA.modulo_instalado(conn) or not CR.disponivel(conn):
        _wa_segredos_migrados = True
        return None
    with conn.transaction():
        resumo = CR.migrar_segredos_antigos(conn)
    _wa_segredos_migrados = True
    return resumo


def tick_envio() -> None:
    """Chamado pelo agendador do servidor: percorre as empresas e envia as mensagens pendentes."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        try:
            migrar_segredos_whatsapp(conn)
        except Exception:  # noqa: BLE001 — a migração nunca derruba o envio; tenta de novo na próxima volta
            log.exception("migração dos tokens antigos do WhatsApp falhou")
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    for cid in empresas:
        try:
            with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
                if "svc.notificacao" in env and canais_ligados(env):
                    enviar_pendentes(env)
        except Exception:  # noqa: BLE001 — o envio nunca derruba o agendador
            log.exception("envio automático falhou (empresa %s)", cid)
