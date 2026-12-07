"""App do console da equipe Mooduo (cloud.mooduo.com.br). Serviço próprio, sem porta publicada (C2 cuida do Compose e do Tunnel).

Rotas: ``GET /`` (painel; ``?visao=&escopo=``; ``&parcial=1`` devolve só o ``<main>``), ``GET /parte/{bloco}`` (um bloco, para
"Tentar de novo"), ``GET /health``. Não estende ``base.html`` nem usa CSS do ERP.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import componentes as c
from . import painel
from .dados import PAPEIS, FonteDados, carregar_fonte
from .equipe import Membro
from .identidade import Identidade, cargo

AQUI = Path(__file__).parent
log = logging.getLogger("mooduo.console")
_ROTULO = dict(PAPEIS)


def criar_app(fonte: FonteDados | None = None, identidade: Identidade | None = None, relogio=None) -> FastAPI:
    app = FastAPI(title="Mooduo Console", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fonte = fonte or carregar_fonte()
    app.state.identidade = identidade or Identidade()
    app.state.relogio = relogio or painel.agora
    tpl = Jinja2Templates(directory=str(AQUI / "templates"))
    app.mount("/static", StaticFiles(directory=str(AQUI / "static")), name="static")

    @app.middleware("http")
    async def cabecalhos(request: Request, call_next):
        r = await call_next(request)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("X-Frame-Options", "DENY")
        r.headers.setdefault("Referrer-Policy", "same-origin")
        if not request.url.path.startswith("/static"):
            r.headers.setdefault("Cache-Control", "no-store")
        return r

    def membro(request: Request) -> Membro:
        return app.state.identidade.membro(request)

    def montar(request: Request, m: Membro) -> tuple[painel.Pagina, str]:
        visoes = m.visoes
        if not visoes:
            raise HTTPException(403, "Sem papel de painel")
        pedida = request.query_params.get("visao")
        if pedida and pedida not in visoes:
            raise HTTPException(403, "Visão não permitida para o seu papel")
        papel = pedida or visoes[0]
        escopo = request.query_params.get("escopo") or "meus"
        if escopo not in ("meus", "todos") or (escopo == "todos" and not m.admin):
            escopo = "meus"
        pg = painel.Pagina(
            papel=papel, escopo=escopo, usuario=m.nome, iniciais=m.iniciais, cargo=cargo(m, papel),
            papeis=[(k, _ROTULO[k]) for k in visoes], todos=m.admin, fonte=app.state.fonte, hoje=app.state.relogio(),
            exemplo=os.getenv("MOODUO_CONSOLE_DADOS", "").strip().lower() == "exemplo",
        )
        return pg, m.email

    @app.get("/health")
    def health():
        return JSONResponse({"ok": True, "servico": "console"})

    @app.get("/", response_class=HTMLResponse)
    def inicio(request: Request, m: Membro = Depends(membro)):
        pg, email = montar(request, m)
        ctx = painel.contexto(pg, email)
        conteudo = painel.miolo(pg, ctx)
        if request.query_params.get("parcial") == "1":
            return HTMLResponse(str(c.M('<main class="cd-conteudo" id="cd-conteudo" data-visao="{v}">{x}</main>', v=pg.papel, x=conteudo)))
        itens = painel.lateral_itens(pg, ctx)
        return tpl.TemplateResponse(
            request, "painel.html",
            dict(lateral=c.lateral(itens, pg.usuario, pg.cargo, pg.iniciais), barra=c.barra("Painel", pg.usuario, pg.iniciais), conteudo=conteudo, papel=pg.papel),
        )

    @app.get("/parte/{bloco}", response_class=HTMLResponse)
    def parte(bloco: str, request: Request, m: Membro = Depends(membro)):
        pg, email = montar(request, m)
        cls = dict(painel.BLOCOS[pg.papel]).get(bloco)
        if cls is None:
            raise HTTPException(404, "Bloco inexistente neste painel")
        return HTMLResponse(str(painel.desenhar_bloco(bloco, cls, pg, painel.contexto(pg, email))))

    return app


def __getattr__(nome: str):  # ``uvicorn mooduo_console.app:app`` cria o app só quando alguém pede
    if nome == "app":
        a = criar_app()
        globals()["app"] = a
        return a
    raise AttributeError(nome)


__all__ = ["criar_app"]
