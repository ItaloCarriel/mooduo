"""Tokens da API do técnico: o gerente gera, vê o último uso e revoga, na tela de Acesso aos serviços."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import acesso as AC
from ..addons.mooduo_service.servico import OsErro
from .records import CONFIG

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _gerente(env):
    from .servico_web import papel_do_env

    if papel_do_env(env)[0] != "gerente":
        raise OsErro("Só o gerente gera e revoga tokens do aplicativo.")


def _tokens(env, user_id) -> list[dict]:
    linhas = env.conn.execute(
        """SELECT id, dispositivo, criado_em, expira_em, ultimo_uso, revogado_em
             FROM svc_token WHERE user_id = %s AND empresa_id = %s ORDER BY criado_em DESC LIMIT 100""",
        (user_id, env.company_id)).fetchall()
    import datetime as dt

    agora = dt.datetime.now(dt.timezone.utc)
    out = []
    for i, disp, criado, expira, uso, revog in linhas:
        estado = "revogado" if revog else ("vencido" if expira <= agora else "ativo")
        out.append({"id": i, "dispositivo": disp or "—", "criado": criado, "expira": expira, "uso": uso, "estado": estado})
    return out


def _contexto(env, rid):
    papel = env["svc.papel"].browse([rid])
    if not papel:
        raise OsErro("Acesso não encontrado nesta empresa.")
    usuario = env["core.user"].browse([papel.user_id])
    return papel, {"id": papel.id, "usuario": usuario.display_name if usuario else "", "papel": papel.papel,
                   "ativo": bool(papel.ativo)}


@router.get("/servicos/acessos/{rid}/tokens", response_class=HTMLResponse)
def tokens_pagina(request: Request, rid: uuid.UUID, novo: str = ""):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        try:
            _gerente(env)
            papel, info = _contexto(env, rid)
        except OsErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/servicos", status_code=303)
        lista = _tokens(env, papel.user_id)
    return render(request, "servicos_tokens.html", ctx, acesso=info, tokens=lista, token_novo=None)


@router.post("/servicos/acessos/{rid}/tokens", response_class=HTMLResponse)
def tokens_gerar(request: Request, rid: uuid.UUID, dispositivo: str = Form("")):
    """Gera o token e mostra uma vez só (depois guarda apenas o hash)."""
    env_of, friendly_error, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _gerente(env)
            papel, info = _contexto(env, rid)
            if not papel.ativo:
                raise OsErro("Este acesso está inativo.")
            token, expira = AC.criar_token(env.conn, papel.user_id, env.company_id, dispositivo)
            lista = _tokens(env, papel.user_id)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, OsErro) else friendly_error(exc))
        return RedirectResponse(f"/servicos/acessos/{rid}/tokens", status_code=303)
    return render(request, "servicos_tokens.html", ctx, acesso=info, tokens=lista,
                  token_novo={"valor": token, "expira": expira, "base": str(request.base_url).rstrip("/")})


@router.post("/servicos/acessos/{rid}/tokens/{tid}/revogar")
def tokens_revogar(request: Request, rid: uuid.UUID, tid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _gerente(env)
            papel, _info = _contexto(env, rid)
            achou = env.conn.execute("SELECT 1 FROM svc_token WHERE id = %s AND user_id = %s AND empresa_id = %s",
                                     (tid, papel.user_id, env.company_id)).fetchone()
            if not achou:
                raise OsErro("Token não encontrado.")
            AC.revogar_token(env.conn, tid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, OsErro) else friendly_error(exc))
        return RedirectResponse(f"/servicos/acessos/{rid}/tokens", status_code=303)
    toast(request, "success", "Token revogado. O aplicativo que o usava precisa entrar de novo.")
    return RedirectResponse(f"/servicos/acessos/{rid}/tokens", status_code=303)


def botoes_papel(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"/servicos/acessos/{rec.id}/tokens", "label": "Tokens do aplicativo", "method": "get"}]


if "svc.papel" in CONFIG:
    CONFIG["svc.papel"]["flow_buttons"] = botoes_papel
