"""Configurações › Balanças: o botão Testar conexão no cadastro e a tela do log de testes e envios."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_settings.balancas import servico
from .records import CONFIG, form_open, list_page

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, toast

    return env_of, friendly_error, load_context, toast


def botoes_balanca(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [
        {"url": f"/configuracoes/balancas/{rec.id}/testar", "label": "Testar conexão", "method": "post", "primary": True},
        {"url": "/configuracoes/balancas/log", "label": "Log de testes", "method": "get"},
    ]


CONFIG["settings.balanca"]["flow_buttons"] = botoes_balanca


@router.post("/configuracoes/balancas/{rid:uuid}/testar")
def testar_conexao(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, toast = _web()
    ctx = load_context(request)
    volta = f"/configuracoes/balancas/{rid}"
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores testam balanças. Peça a um deles.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            balanca = env["settings.balanca"].browse([rid])
            if not balanca:
                toast(request, "error", "Essa balança não está disponível nesta empresa.")
                return RedirectResponse("/configuracoes/balancas", status_code=303)
            r = servico.testar_conexao(env, balanca)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success" if r.ok else "error", r.mensagem)
    return RedirectResponse(volta, status_code=303)


# O log é só leitura: a lista e a ficha existem; não há rota de criar, editar nem arquivar.
@router.get("/configuracoes/balancas/log", response_class=HTMLResponse)
def log_lista(request: Request, q: str = "", offset: int = 0):
    return list_page(request, "settings.balanca_log", q, [], "", None, offset)


@router.get("/configuracoes/balancas/log/{rid:uuid}", response_class=HTMLResponse)
def log_ficha(request: Request, rid: uuid.UUID):
    return form_open(request, "settings.balanca_log", rid)
