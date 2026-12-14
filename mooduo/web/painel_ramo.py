"""Painel inicial do salão, da barbearia, da oficina e da refrigeração (um por aplicativo): cards, gráficos e a agenda do dia.

A lógica é uma só (``mooduo_service.painel``); cada ramo tem a sua rota (``/salao`` e ``/barbearia``) em um arquivo próprio
(``salao_web.py`` e ``barbearia_web.py``), para valer pelo módulo dele: sem o módulo instalado, o endereço responde 404.
Os cards e as barras abrem as listas do Serviços já filtradas (``?f=``), dentro do aplicativo do ramo (``?app=``).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

# nome do aplicativo e como o ramo chama quem atende
RAMOS = {
    "salao": {"nome": "Salão de beleza", "profissional": "Profissional", "profissionais": "profissionais"},
    "barbearia": {"nome": "Barbearia", "profissional": "Barbeiro", "profissionais": "barbeiros"},
    "oficina": {"nome": "Oficina", "profissional": "Mecânico", "profissionais": "mecânicos"},
    "refrigeracao": {"nome": "Refrigeração", "profissional": "Técnico", "profissionais": "técnicos"},
}


def _web():
    from .app import env_of, load_context, render

    return env_of, load_context, render


def criar_router(chave: str) -> APIRouter:
    router = APIRouter()
    cfg = RAMOS[chave]

    @router.get(f"/{chave}", response_class=HTMLResponse)
    def painel_pagina(request: Request, periodo: str = "hoje"):
        from .. import db
        from ..addons.mooduo_service import painel as PN
        from ..addons.mooduo_service.acesso import papel_do_usuario

        env_of, load_context, render = _web()
        ctx = load_context(request)
        with db.init_pool().connection() as conn:
            papel, tecnico_id = papel_do_usuario(conn, ctx["user"]["id"], ctx["company_id"], bool(ctx["user"].get("is_admin")))
        with env_of(ctx) as env:
            d = PN.painel(env, periodo=periodo, papel=papel, tecnico_id=tecnico_id)
        def os_url(**kw):
            return PN.link(chave, de=kw.pop("de", d["de"]), ate=kw.pop("ate", d["ate"]), **kw)

        def ag_url(estado=""):
            return PN.link(chave, modelo="agenda", de=d["de"], ate=d["agenda_ate"], estado=estado)

        return render(request, "painel_ramo.html", ctx, d=d, app_chave=chave, app_nome=cfg["nome"], rotulos=cfg,
                      os_url=os_url, ag_url=ag_url)

    return router
