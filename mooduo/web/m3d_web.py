"""App Personalizador 3D (mooduo_3d), etapa E1: o roteador do módulo, só com o catálogo (/3d).

Só existe com o módulo instalado (``ROTAS_SOB_DEMANDA`` em app.py) e ligado na empresa (guarda de módulo do app). O
editor, os projetos, a exportação e a administração entram nas etapas E3 a E5 (plano do Arquiteto, §5.4).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..addons.mooduo_3d import acesso as A3
from ..addons.mooduo_3d import catalogo as C3
from ..orm import AccessError
from .app import env_of, load_context, render

router = APIRouter()


@router.get("/3d", response_class=HTMLResponse)
def catalogo(request: Request, q: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        try:
            modelos = C3.modelos_visiveis(env, q)
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        admin = A3.e_administrador(env.acesso)
    return render(request, "m3d_catalogo.html", ctx, modelos=modelos, q=(q or "").strip(), admin=admin)
