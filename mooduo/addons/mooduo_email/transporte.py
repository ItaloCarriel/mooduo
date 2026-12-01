"""Transporte SMTP: monta a mensagem (texto + HTML, anexos, CC/CCO, Responder-para) e entrega a um servidor SMTP.

Serve a qualquer provedor que fale SMTP com usuário e senha (Gmail/Workspace com senha de app, Outlook/M365,
Amazon SES, Brevo, Locaweb, o servidor próprio do Mooduo…). Nada aqui grava em banco nem escreve a senha em log.

Trava de segurança (``MOODUO_EMAIL_ENVIO_REAL``): enquanto não for 1, toda mensagem sai pelo servidor padrão da
instalação (o servidor próprio, que em teste entrega na caixa de captura Mailpit), nunca pelo provedor da empresa.
"""

from __future__ import annotations

from email import policy as _policy
import os
import re
import smtplib
import ssl
import uuid
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parseaddr

_POLITICA = _policy.default.clone(max_line_length=998)   # não quebra cabeçalho longo (List-Unsubscribe)
EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


class TransporteErro(Exception):
    """Falha de envio. ``definitivo`` = não adianta tentar de novo (ex.: destinatário recusado)."""

    def __init__(self, msg: str, definitivo: bool = False):
        super().__init__(msg)
        self.definitivo = definitivo


# ------------------------------------------------------------------ configuração da instalação
def envio_real() -> bool:
    return (os.getenv("MOODUO_EMAIL_ENVIO_REAL") or "0").strip().lower() in ("1", "true", "sim", "yes")


def config_padrao() -> dict | None:
    """Servidor padrão da instalação (o servidor próprio do Mooduo, no docker compose). None se não houver."""
    host = (os.getenv("MOODUO_SMTP_HOST") or "").strip()
    if not host:
        return None
    remetente = (os.getenv("MOODUO_SMTP_REMETENTE") or "").strip() or "nao-responda@mooduo.local"
    nome, email = parseaddr(remetente)
    return {"origem": "padrao", "nome_servidor": "Servidor próprio do Mooduo", "host": host,
            "porta": int(os.getenv("MOODUO_SMTP_PORTA") or 587),
            "seguranca": (os.getenv("MOODUO_SMTP_SEGURANCA") or "starttls").strip().lower(),
            "verificar_tls": (os.getenv("MOODUO_SMTP_VERIFICAR_TLS") or "1").strip() not in ("0", "false", "nao"),
            "usuario": (os.getenv("MOODUO_SMTP_USUARIO") or "").strip() or None,
            "senha": os.getenv("MOODUO_SMTP_SENHA") or None,
            "remetente_email": email or remetente, "remetente_nome": nome or None, "responder_para": None,
            "limite_por_minuto": int(os.getenv("MOODUO_SMTP_LIMITE_POR_MINUTO") or 120)}


# ------------------------------------------------------------------ endereços
def lista_emails(texto: str | None) -> list[str]:
    """'a@b.com, Fulano <c@d.com>; e@f.com' -> ['a@b.com', 'c@d.com', 'e@f.com'] (sem repetir)."""
    if not texto:
        return []
    out: list[str] = []
    for _nome, email in getaddresses([str(texto).replace(";", ",")]):
        email = (email or "").strip()
        if email and email.lower() not in (e.lower() for e in out):
            out.append(email)
    return out


def email_valido(email: str) -> bool:
    return bool(EMAIL_RE.match(email or ""))


def html_para_texto(html: str) -> str:
    texto = re.sub(r"(?is)<(script|style).*?</\1>", "", html or "")
    texto = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>|</tr>", "\n", texto)
    texto = re.sub(r'(?i)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"\2 (\1)", texto)
    texto = re.sub(r"<[^>]+>", "", texto)
    import html as _h

    texto = _h.unescape(texto)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linha.strip() for linha in texto.splitlines())).strip()


# ------------------------------------------------------------------ montagem
def montar(cfg: dict, *, para: list[str], assunto: str, html: str | None = None, texto: str | None = None,
           cc: list[str] | None = None, responder_para: str | None = None, anexos: list[tuple] | None = None,
           cabecalhos: dict | None = None, nome_remetente: str | None = None) -> EmailMessage:
    """Monta a mensagem MIME. ``anexos`` = [(nome, bytes, mimetype)]. CCO não vai no cabeçalho (só no envelope)."""
    msg = EmailMessage(policy=_POLITICA)
    dominio = (cfg["remetente_email"].rsplit("@", 1)[-1] or "mooduo.local").strip()
    msg["From"] = formataddr((nome_remetente or cfg.get("remetente_nome") or "", cfg["remetente_email"]))
    msg["To"] = ", ".join(para)
    if cc:
        msg["Cc"] = ", ".join(cc)
    rp = responder_para or cfg.get("responder_para")
    if rp:
        msg["Reply-To"] = rp
    msg["Subject"] = (assunto or "").replace("\r", " ").replace("\n", " ").strip() or "(sem assunto)"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(idstring=uuid.uuid4().hex[:12], domain=dominio)
    for k, v in (cabecalhos or {}).items():
        if v:
            msg[k] = v
    texto = texto or (html_para_texto(html) if html else "")
    msg.set_content(texto or " ")
    if html:
        msg.add_alternative(html, subtype="html")
    for nome, conteudo, mime in anexos or []:
        principal, _, sub = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(bytes(conteudo), maintype=principal or "application", subtype=sub or "octet-stream",
                           filename=nome)
    return msg


# ------------------------------------------------------------------ envio
def _contexto_tls(verificar: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verificar:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _abrir(cfg: dict, smtp_cls=None, timeout: int = 20):
    seg = (cfg.get("seguranca") or "starttls").lower()
    tls = _contexto_tls(cfg.get("verificar_tls", True))
    if seg == "ssl":
        s = (smtp_cls or smtplib.SMTP_SSL)(cfg["host"], int(cfg["porta"]), timeout=timeout, context=tls)
    else:
        s = (smtp_cls or smtplib.SMTP)(cfg["host"], int(cfg["porta"]), timeout=timeout)
    return s, seg, tls


def _sessao(s, seg: str, tls, cfg: dict) -> None:
    if seg == "starttls":
        s.starttls(context=tls)
    if cfg.get("usuario"):
        s.login(cfg["usuario"], cfg.get("senha") or "")


def _traduzir(exc: Exception) -> TransporteErro:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return TransporteErro("O servidor de e-mail recusou o usuário ou a senha. No Gmail, use uma senha de app.")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        rec = getattr(exc, "recipients", None) or {}
        quem = ", ".join(rec.keys())
        # 4xx = recusa temporária (ex.: domínio não achado agora, caixa cheia): vale tentar de novo; 5xx = definitiva
        codigos = [int(v[0]) for v in rec.values() if isinstance(v, tuple) and v and str(v[0]).isdigit()]
        definitivo = not codigos or any(c >= 500 for c in codigos)
        motivo = "" if definitivo else " por enquanto (recusa temporária; vai tentar de novo)"
        return TransporteErro(f"O servidor recusou o destinatário {quem}".strip() + motivo + ".", definitivo=definitivo)
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return TransporteErro("O servidor recusou o remetente. Confira se o e-mail do remetente pertence à conta "
                              "ou ao domínio autorizado no provedor.", definitivo=False)
    if isinstance(exc, smtplib.SMTPDataError) and 500 <= int(getattr(exc, "smtp_code", 0) or 0) < 600:
        return TransporteErro(f"O servidor recusou a mensagem ({exc.smtp_code}).", definitivo=True)
    if isinstance(exc, ssl.SSLError):
        return TransporteErro("Falha na conexão segura (TLS). Confira a porta e o tipo de segurança.")
    if isinstance(exc, (TimeoutError, OSError)) and not isinstance(exc, smtplib.SMTPException):
        return TransporteErro(f"Sem conexão com o servidor de e-mail ({type(exc).__name__}).")
    return TransporteErro(f"Falha ao enviar o e-mail ({type(exc).__name__}).")


def enviar(cfg: dict, msg: EmailMessage, destinatarios: list[str], *, smtp_cls=None) -> str:
    """Entrega ``msg`` aos ``destinatarios`` (Para + CC + CCO). Devolve o Message-ID. Levanta ``TransporteErro``."""
    if not destinatarios:
        raise TransporteErro("Sem destinatário.", definitivo=True)
    try:
        s, seg, tls = _abrir(cfg, smtp_cls)
        with s:
            _sessao(s, seg, tls, cfg)
            no_cabecalho = [e.lower() for e in lista_emails(msg.get("To")) + lista_emails(msg.get("Cc"))]
            if sorted(no_cabecalho) == sorted(e.lower() for e in destinatarios):
                recusados = s.send_message(msg)                       # o envelope sai do próprio cabeçalho
            else:                                                     # com CCO: o envelope leva quem não aparece
                recusados = s.send_message(msg, to_addrs=destinatarios)
    except TransporteErro:
        raise
    except Exception as exc:  # noqa: BLE001 — qualquer falha vira mensagem amigável, sem a senha
        raise _traduzir(exc) from None
    if recusados and len(recusados) >= len(destinatarios):
        raise TransporteErro("O servidor recusou todos os destinatários.", definitivo=True)
    return msg["Message-ID"]


def testar_conexao(cfg: dict, *, smtp_cls=None) -> str:
    """Conecta, faz a criptografia e o login, e sai, sem enviar nada. Devolve um texto de sucesso."""
    try:
        s, seg, tls = _abrir(cfg, smtp_cls, timeout=15)
        with s:
            _sessao(s, seg, tls, cfg)
            s.noop()
    except Exception as exc:  # noqa: BLE001
        raise _traduzir(exc) from None
    return f"Conectou em {cfg['host']}:{cfg['porta']} ({cfg.get('seguranca')}) e o login foi aceito."
