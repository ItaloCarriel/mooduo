"""Pet shop: avisos do dia (vacinas, pacotes e aniversários). Só existe com o módulo instalado."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/petshop/avisos", response_class=HTMLResponse)
def avisos_pagina(request: Request):
    from ..addons.mooduo_petshop import avisos as AV
    from .app import env_of, load_context, render

    ctx = load_context(request)
    with env_of(ctx) as env:
        lista = AV.avisos(env, 30)
    return render(request, "petshop_avisos.html", ctx, avisos=lista)
