"""Verificação em duas etapas (TOTP): regra, armazenamento e telas.

* Opcional por usuário (Configurações Gerais › Minha segurança). Com ``MOODUO_2FA_OBRIGATORIO_ADMIN=1`` o administrador
  só entra depois de ativar: logo após a senha ele cai na tela de ativação (QR + código de conferência).
* Segredo cifrado no banco (Fernet, chave derivada de ``MOODUO_SECRET_KEY``). Se a chave do servidor mudar, o segredo
  não abre mais: só os códigos de recuperação entram (e ``python -m mooduo reset-2fa <usuário>`` zera).
* Códigos de recuperação: 10, de uso único, guardados só como hash.
* Um código TOTP não vale duas vezes (``ultimo_passo``). Erros de código contam no limite de tentativas
  (``limite_login``), com a chave ``2fa:<usuário>``.
* Depois da senha certa, a sessão guarda só ``p2fa`` (usuário, expira em 10 min): sem ``uid``, nada do sistema abre.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import os
import re
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from .. import db
from ..config import settings
from ..security import verify_password
from . import limite_login as _lim
from . import totp

log = logging.getLogger("mooduo.login")
router = APIRouter()

VALIDADE_PENDENTE = 600
QTD_RECUPERACAO = 10
_ALFABETO = "abcdefghjkmnpqrstuvwxyz23456789"          # sem 0/o/1/i/l


def obrigatorio_para_admin() -> bool:
    return os.getenv("MOODUO_2FA_OBRIGATORIO_ADMIN", "").strip().lower() in {"1", "true", "yes", "sim", "on"}


# ------------------------------------------------------------------ cifra e códigos
class SegredoIlegivel(Exception):
    pass


def _fernet() -> Fernet:
    chave = hashlib.sha256(f"mooduo-2fa:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chave))


def _cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode()).decode("ascii")


def _decifrar(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode()
    except (InvalidToken, ValueError):
        raise SegredoIlegivel from None


def _normalizar(codigo: str) -> str:
    return re.sub(r"[\s-]", "", (codigo or "").lower())


def _hash(codigo: str) -> str:
    return hashlib.sha256(_normalizar(codigo).encode()).hexdigest()


def _novos_codigos() -> list[str]:
    def um() -> str:
        s = "".join(secrets.choice(_ALFABETO) for _ in range(10))
        return f"{s[:5]}-{s[5:]}"
    return [um() for _ in range(QTD_RECUPERACAO)]


# ------------------------------------------------------------------ armazenamento
def ativo(conn, uid) -> bool:
    r = conn.execute("SELECT ativo FROM core_user_2fa WHERE user_id=%s", (uid,)).fetchone()
    return bool(r and r[0])


def codigos_restantes(conn, uid) -> int:
    return conn.execute("SELECT count(*) FROM core_user_2fa_recuperacao WHERE user_id=%s AND usado_em IS NULL",
                        (uid,)).fetchone()[0]


def segredo_pendente(conn, uid) -> str:
    """Segredo ainda não confirmado (cria um na primeira vez; recarregar a tela mostra o mesmo QR)."""
    r = conn.execute("SELECT segredo_cifrado, ativo FROM core_user_2fa WHERE user_id=%s", (uid,)).fetchone()
    if r and r[1]:
        raise ValueError("A verificação em duas etapas já está ativa.")
    if r:
        try:
            return _decifrar(r[0])
        except SegredoIlegivel:
            pass
    novo = totp.novo_segredo()
    conn.execute("""INSERT INTO core_user_2fa (user_id, segredo_cifrado, ativo, ultimo_passo) VALUES (%s, %s, false, 0)
                    ON CONFLICT (user_id) DO UPDATE SET segredo_cifrado = EXCLUDED.segredo_cifrado, ativo = false,
                                                         ultimo_passo = 0, criado_em = now(), confirmado_em = NULL""",
                 (uid, _cifrar(novo)))
    return novo


def _trocar_codigos(conn, uid) -> list[str]:
    codigos = _novos_codigos()
    conn.execute("DELETE FROM core_user_2fa_recuperacao WHERE user_id=%s", (uid,))
    for c in codigos:
        conn.execute("INSERT INTO core_user_2fa_recuperacao (user_id, codigo_hash) VALUES (%s, %s)", (uid, _hash(c)))
    return codigos


def confirmar_ativacao(conn, uid, tentativa: str) -> list[str] | None:
    """Confere o código do aplicativo contra o segredo pendente; ativa e devolve os códigos de recuperação."""
    r = conn.execute("SELECT segredo_cifrado, ativo FROM core_user_2fa WHERE user_id=%s FOR UPDATE", (uid,)).fetchone()
    if not r or r[1]:
        return None
    try:
        passo = totp.verificar(_decifrar(r[0]), tentativa)
    except SegredoIlegivel:
        return None
    if passo is None:
        return None
    conn.execute("UPDATE core_user_2fa SET ativo=true, ultimo_passo=%s, confirmado_em=now() WHERE user_id=%s",
                 (passo, uid))
    return _trocar_codigos(conn, uid)


def conferir(conn, uid, entrada: str) -> bool:
    """Código TOTP (6 dígitos, uma vez só) ou código de recuperação (uso único)."""
    entrada = (entrada or "").strip()
    if not entrada:
        return False
    if re.fullmatch(r"\d{3}\s?\d{3}", entrada):
        r = conn.execute("SELECT segredo_cifrado, ultimo_passo FROM core_user_2fa WHERE user_id=%s AND ativo FOR UPDATE",
                         (uid,)).fetchone()
        if not r:
            return False
        try:
            passo = totp.verificar(_decifrar(r[0]), entrada, int(r[1]))
        except SegredoIlegivel:
            log.warning("2FA: segredo do usuário %s não abre (MOODUO_SECRET_KEY mudou?); só recuperação entra", uid)
            return False
        if passo is None:
            return False
        conn.execute("UPDATE core_user_2fa SET ultimo_passo=%s WHERE user_id=%s", (passo, uid))
        return True
    gasto = conn.execute("""UPDATE core_user_2fa_recuperacao SET usado_em=now()
                             WHERE user_id=%s AND codigo_hash=%s AND usado_em IS NULL RETURNING id""",
                         (uid, _hash(entrada))).fetchone()
    return bool(gasto)


def desativar(conn, uid) -> None:
    conn.execute("DELETE FROM core_user_2fa_recuperacao WHERE user_id=%s", (uid,))
    conn.execute("DELETE FROM core_user_2fa WHERE user_id=%s", (uid,))


def novos_codigos(conn, uid) -> list[str]:
    return _trocar_codigos(conn, uid)


def qr_svg(uri: str) -> str:
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg[svg.index("<svg"):]


def formatar_segredo(segredo: str) -> str:
    return " ".join(segredo[i:i + 4] for i in range(0, len(segredo), 4))


# ------------------------------------------------------------------ login em duas etapas
def apos_senha(request: Request, row, login: str):
    """Chamado com a senha já conferida. Devolve o redirecionamento da etapa 2, ou None (entra direto)."""
    uid = row[0]
    with db.init_pool().connection() as conn:
        tem = ativo(conn, uid)
    obrigada = obrigatorio_para_admin() and bool(row[5])
    if not tem and not obrigada:
        return None
    request.session.clear()
    request.session["p2fa"] = {"uid": str(uid), "company_id": str(row[2]), "debug": bool(row[3] and row[4]),
                               "login": login.strip().lower(), "ativar": not tem,
                               "exp": int(time.time()) + VALIDADE_PENDENTE}
    return RedirectResponse("/login/2fa" if tem else "/login/2fa/ativar", status_code=303)


def _pendente(request: Request, ativar: bool | None = None) -> dict | None:
    p = request.session.get("p2fa")
    if not isinstance(p, dict) or int(p.get("exp") or 0) < time.time():
        request.session.pop("p2fa", None)
        return None
    if ativar is not None and bool(p.get("ativar")) != ativar:
        return None
    return p


def _concluir(request: Request, p: dict) -> None:
    request.session.clear()
    sess = {"uid": p["uid"], "company_id": p["company_id"]}
    if p.get("debug"):
        sess["debug"] = "1"
    request.session.update(sess)
    _lim.registrar_sucesso("2fa:" + p["uid"])


def _web():
    from .app import load_context, render, toast

    return load_context, render, toast


ERRO_CODIGO_LOGIN = "Código incorreto ou já usado. Confira o aplicativo ou use um código de recuperação."
ERRO_CODIGO_ATIVAR = "Código incorreto. Digite o código de 6 dígitos que o aplicativo mostra agora."
ERRO_SENHA_CODIGO = "Senha ou código incorretos. Confira e tente de novo."


def _recusa_por_limite(request: Request, render, toast, template: str, espera: int, **kw):
    toast(request, "error", _lim.mensagem(espera))
    resp = render(request, template, None, **kw)
    resp.status_code = 429
    resp.headers["Retry-After"] = str(espera)
    return resp


@router.get("/login/2fa")
def login_2fa_pagina(request: Request):
    _, render, _t = _web()
    if not _pendente(request, ativar=False):
        return RedirectResponse("/login", status_code=303)
    return render(request, "login_2fa.html", None)


@router.post("/login/2fa")
def login_2fa(request: Request, codigo: str = Form("")):
    _, render, toast = _web()
    p = _pendente(request, ativar=False)
    if not p:
        return RedirectResponse("/login", status_code=303)
    ip, chave = _lim.ip_do_cliente(request), "2fa:" + p["uid"]
    espera = _lim.segundos_bloqueado(ip, chave)
    if espera:
        log.warning("2FA recusado (limite de tentativas): usuário=%s ip=%s", p["login"][:60], ip)
        return _recusa_por_limite(request, render, toast, "login_2fa.html", espera)
    with db.init_pool().connection() as conn:
        with conn.transaction():
            ok = conferir(conn, p["uid"], codigo)
    if not ok:
        _lim.registrar_falha(ip, chave)
        log.warning("2FA: código incorreto ou já usado: usuário=%s ip=%s", p["login"][:60], ip)
        # o erro fica junto do campo (mesma tela, 400), não num aviso no topo
        resp = render(request, "login_2fa.html", None, erro=ERRO_CODIGO_LOGIN)
        resp.status_code = 400
        return resp
    _concluir(request, p)
    return RedirectResponse("/", status_code=303)


def _pagina_ativar(request: Request, uid, login: str, *, modo: str, ctx=None, status: int = 200,
                   erro: str | None = None):
    _, render, _t = _web()
    with db.init_pool().connection() as conn:
        with conn.transaction():
            segredo = segredo_pendente(conn, uid)
    resp = render(request, "doisfatores_ativar.html", ctx, modo=modo, segredo=formatar_segredo(segredo),
                  qr=qr_svg(totp.uri(segredo, login)),
                  acao="/login/2fa/ativar" if modo == "login" else "/conta/seguranca/ativar", erro=erro)
    resp.status_code = status
    return resp


@router.get("/login/2fa/ativar")
def login_ativar_pagina(request: Request):
    p = _pendente(request, ativar=True)
    if not p:
        return RedirectResponse("/login", status_code=303)
    return _pagina_ativar(request, p["uid"], p["login"], modo="login")


@router.post("/login/2fa/ativar")
def login_ativar(request: Request, codigo: str = Form("")):
    load_context, render, toast = _web()
    p = _pendente(request, ativar=True)
    if not p:
        return RedirectResponse("/login", status_code=303)
    ip, chave = _lim.ip_do_cliente(request), "2fa:" + p["uid"]
    espera = _lim.segundos_bloqueado(ip, chave)
    if espera:
        return _recusa_por_limite(request, render, toast, "login.html", espera)
    with db.init_pool().connection() as conn:
        with conn.transaction():
            codigos = confirmar_ativacao(conn, p["uid"], codigo)
    if not codigos:
        _lim.registrar_falha(ip, chave)
        # mesma tela com o erro no campo; o segredo pendente é o mesmo (o QR já escaneado continua valendo)
        return _pagina_ativar(request, p["uid"], p["login"], modo="login", status=400, erro=ERRO_CODIGO_ATIVAR)
    _concluir(request, p)
    return render(request, "doisfatores_codigos.html", load_context(request), codigos=codigos)


# ------------------------------------------------------------------ Minha segurança (logado)
@router.get("/conta/seguranca")
def conta_seguranca(request: Request):
    load_context, _r, _t = _web()
    return _pagina_seguranca(request, load_context(request))


def _pagina_seguranca(request: Request, ctx, *, status: int = 200, erro: str | None = None,
                      erro_form: str | None = None):
    _, render, _t = _web()
    with db.init_pool().connection() as conn:
        ligado = ativo(conn, ctx["user"]["id"])
        restantes = codigos_restantes(conn, ctx["user"]["id"]) if ligado else 0
    resp = render(request, "conta_seguranca.html", ctx, ligado=ligado, restantes=restantes,
                  obrigatorio=obrigatorio_para_admin() and ctx["user"]["is_admin"], erro=erro, erro_form=erro_form)
    resp.status_code = status
    return resp


@router.get("/conta/seguranca/ativar")
def conta_ativar_pagina(request: Request):
    load_context, _r, toast = _web()
    ctx = load_context(request)
    with db.init_pool().connection() as conn:
        if ativo(conn, ctx["user"]["id"]):
            toast(request, "info", "A verificação em duas etapas já está ativa.")
            return RedirectResponse("/conta/seguranca", status_code=303)
    return _pagina_ativar(request, ctx["user"]["id"], ctx["user"]["login"], modo="conta", ctx=ctx)


@router.post("/conta/seguranca/ativar")
def conta_ativar(request: Request, codigo: str = Form("")):
    load_context, render, toast = _web()
    ctx = load_context(request)
    uid = ctx["user"]["id"]
    ip, chave = _lim.ip_do_cliente(request), "2fa:" + str(uid)
    espera = _lim.segundos_bloqueado(ip, chave)
    if espera:
        toast(request, "error", _lim.mensagem(espera))
        return RedirectResponse("/conta/seguranca", status_code=303)
    with db.init_pool().connection() as conn:
        with conn.transaction():
            codigos = confirmar_ativacao(conn, uid, codigo)
    if not codigos:
        _lim.registrar_falha(ip, chave)
        return _pagina_ativar(request, uid, ctx["user"]["login"], modo="conta", ctx=ctx, status=400,
                              erro=ERRO_CODIGO_ATIVAR)
    _lim.registrar_sucesso(chave)
    return render(request, "doisfatores_codigos.html", ctx, codigos=codigos)


def _senha_e_codigo(request: Request, ctx, senha: str, codigo: str, toast) -> bool | None:
    """Ações sensíveis (desativar, novos códigos) pedem a senha e um código válido, com o mesmo limite do login.
    True = conferiu; False = bloqueado pelo limite (aviso no topo); None = senha ou código incorretos."""
    uid = ctx["user"]["id"]
    ip, chave = _lim.ip_do_cliente(request), "2fa:" + str(uid)
    espera = _lim.segundos_bloqueado(ip, chave)
    if espera:
        toast(request, "error", _lim.mensagem(espera))
        return False
    with db.init_pool().connection() as conn:
        with conn.transaction():
            h = conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (uid,)).fetchone()
            ok = bool(h and verify_password(senha, h[0])) and conferir(conn, uid, codigo)
    if not ok:
        _lim.registrar_falha(ip, chave)
        return None
    _lim.registrar_sucesso(chave)
    return True


@router.post("/conta/seguranca/desativar")
def conta_desativar(request: Request, senha: str = Form(""), codigo: str = Form("")):
    load_context, _r, toast = _web()
    ctx = load_context(request)
    if obrigatorio_para_admin() and ctx["user"]["is_admin"]:
        toast(request, "error", "A instalação exige a verificação em duas etapas para administradores.")
        return RedirectResponse("/conta/seguranca", status_code=303)
    ok = _senha_e_codigo(request, ctx, senha, codigo, toast)
    if ok is None:
        return _pagina_seguranca(request, ctx, status=400, erro=ERRO_SENHA_CODIGO, erro_form="desativar")
    if ok:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                desativar(conn, ctx["user"]["id"])
        toast(request, "success", "Verificação em duas etapas desativada.")
    return RedirectResponse("/conta/seguranca", status_code=303)


@router.post("/conta/seguranca/codigos")
def conta_novos_codigos(request: Request, senha: str = Form(""), codigo: str = Form("")):
    load_context, render, toast = _web()
    ctx = load_context(request)
    ok = _senha_e_codigo(request, ctx, senha, codigo, toast)
    if ok is None:
        return _pagina_seguranca(request, ctx, status=400, erro=ERRO_SENHA_CODIGO, erro_form="codigos")
    if not ok:
        return RedirectResponse("/conta/seguranca", status_code=303)
    with db.init_pool().connection() as conn:
        with conn.transaction():
            codigos = novos_codigos(conn, ctx["user"]["id"])
    return render(request, "doisfatores_codigos.html", ctx, codigos=codigos)
