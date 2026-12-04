"""Ficha da cliente do salão (``/clientes/{id}/ficha-salao``): alertas, anamnese, histórico e fotos."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import ficha as FH
from ..addons.mooduo_service.servico import OsErro

router = APIRouter()


@router.get("/clientes/{rid}/ficha-salao", response_class=HTMLResponse)
def ficha_pagina(request: Request, rid: uuid.UUID):
    from .app import env_of, load_context, render, toast
    from .servico_web import papel_do_env

    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            filtro = None
            papel, tecnico_id = papel_do_env(env)
            if papel == "tecnico":                     # o técnico vê só os atendimentos dele
                from ..addons.mooduo_service.acesso import ordens_do_tecnico

                filtro = ordens_do_tecnico(env, tecnico_id)
            dados = FH.ficha_da_cliente(env, rid, filtro)
            from ..views import ramo_do_env

            barbearia = ramo_do_env(env) == "barbearia"     # "deste cliente" no lugar de "desta cliente"
    except OsErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse("/clientes", status_code=303)
    return render(request, "salao_ficha.html", ctx, f=dados, barbearia=barbearia)
