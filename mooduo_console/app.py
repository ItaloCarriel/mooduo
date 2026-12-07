"""App do console da equipe Mooduo (cloud.mooduo.com.br). Serviço próprio, sem porta publicada (C2 cuida do Compose e do Tunnel).

Rotas: ``GET /`` (painel; ``?visao=&escopo=``; ``&parcial=1`` devolve só o ``<main>``), ``GET /parte/{bloco}`` (um bloco, para
"Tentar de novo"), ``GET /health``. Não estende ``base.html`` nem usa CSS do ERP.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import componentes as c
from . import acesso, painel
from .telas import montar as telas
from .telas.areas import AREAS, abre_base_de_cliente, pode
from .telas.fonte import da_fonte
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
            dict(lateral=c.lateral(itens, pg.usuario, pg.cargo, pg.iniciais, config="/configuracoes" if m.admin else None), barra=c.barra("Painel", pg.usuario, pg.iniciais), conteudo=conteudo, papel=pg.papel),
        )

    @app.get("/parte/{bloco}", response_class=HTMLResponse)
    def parte(bloco: str, request: Request, m: Membro = Depends(membro)):
        pg, email = montar(request, m)
        cls = dict(painel.BLOCOS[pg.papel]).get(bloco)
        if cls is None:
            raise HTTPException(404, "Bloco inexistente neste painel")
        return HTMLResponse(str(painel.desenhar_bloco(bloco, cls, pg, painel.contexto(pg, email))))

    app.state.registro_acesso = acesso.RegistroLog()
    _rotas_telas(app, tpl, membro)
    return app


def _rotas_telas(app: FastAPI, tpl: Jinja2Templates, membro) -> None:
    """Telas da lateral (montagem do Design): listas, fichas e ``POST /acesso/{alvo}``."""

    def exemplo() -> bool:
        return os.getenv("MOODUO_CONSOLE_DADOS", "").strip().lower() == "exemplo"

    def moldura(request: Request, m: Membro, tela: telas.Tela):
        """Página inteira (lateral + barra + painel de controle + conteúdo) ou, com ``parcial=1``, só ``div#cd-area``."""
        corpo = c.M('<div class="cd-area-wrap" id="cd-area" data-titulo="{t}" data-area="{a}">{x}</div>', t=tela.titulo, a=AREAS[tela.area].chave, x=tela.conteudo)
        if request.query_params.get("parcial") == "1":
            return HTMLResponse(str(corpo))
        pg = _pg_lateral(app, m)
        itens = painel.lateral_itens(pg, painel.contexto(pg, m.email), ativo=AREAS[tela.area].chave)
        return tpl.TemplateResponse(
            request, "area.html",
            dict(
                lateral=c.lateral(itens, m.nome, m.cargo, m.iniciais, config="/configuracoes" if m.admin else None, config_ativo=(tela.area == "configuracoes")),
                barra=c.barra(tela.titulo, m.nome, m.iniciais),
                corpo=corpo,
                titulo_area=tela.titulo,
            ),
        )

    def negar(m: Membro, area: str) -> None:
        if not pode(m, area):
            raise HTTPException(403, "Seu papel não abre esta área")

    LISTAS = {
        "clientes": telas.tela_clientes,
        "vendas": telas.tela_vendas,
        "implantacao": telas.tela_implantacao,
        "suporte": telas.tela_suporte,
        "demos": telas.tela_demos,
    }

    def lista(area: str, request: Request, m: Membro):
        negar(m, area)
        vista = request.query_params.get("vista") or ""
        ctx = painel.contexto(_pg_lateral(app, m), m.email)
        t = LISTAS[area](app.state.fonte, m, ctx, vista, exemplo())
        return moldura(request, m, t)

    for area in LISTAS:
        app.add_api_route(f"/{area}", _fabrica_lista(lista, area, membro), methods=["GET"], response_class=HTMLResponse)

    @app.get("/agenda", response_class=HTMLResponse)
    def agenda_(request: Request, m: Membro = Depends(membro)):
        negar(m, "agenda")
        ctx = painel.contexto(_pg_lateral(app, m), m.email)
        t = telas.tela_agenda(app.state.fonte, m, ctx, request.query_params.get("vista") or "", exemplo(), app.state.relogio())
        return moldura(request, m, t)

    @app.get("/configuracoes", response_class=HTMLResponse)
    def configuracoes_(request: Request, m: Membro = Depends(membro)):
        negar(m, "configuracoes")  # D8: só gerente/admin
        t = telas.tela_configuracoes(_equipe_config(app, exemplo()), exemplo())
        return moldura(request, m, t)

    FICHAS = {
        "clientes": ("clientes", telas.ficha_cliente),
        "vendas": ("vendas", telas.ficha_negociacao),
        "implantacao": ("implantacao", telas.ficha_implantacao),
        "suporte": ("suporte", telas.ficha_chamado),
        "demos": ("demos", telas.ficha_demo),
    }

    def ficha(area: str, ident: str, request: Request, m: Membro):
        negar(m, area)
        ctx = painel.contexto(_pg_lateral(app, m), m.email)
        t = FICHAS[area][1](app.state.fonte, m, ctx, ident, exemplo())
        if t is None:
            raise HTTPException(404, "Registro não encontrado ou fonte não ligada")
        return moldura(request, m, t)

    for area in FICHAS:
        app.add_api_route(f"/{area}/{{ident}}", _fabrica_ficha(ficha, area, membro), methods=["GET"], response_class=HTMLResponse)

    @app.post("/acesso/{alvo}")
    def abrir_acesso(alvo: str, request: Request, m: Membro = Depends(membro)):
        """Registra quem e quando e responde 303 para o /login do cliente (ou da demo). Vendedor só abre demo (8.25)."""
        destino = da_fonte(app.state.fonte).destino_login(alvo)
        if destino is None:
            raise HTTPException(404, "Endereço do login ainda não ligado a este cliente")
        url, tipo = destino
        if tipo == "cliente" and not abre_base_de_cliente(m):
            raise HTTPException(403, "Vendedor não abre a base de um cliente")
        chamado = request.query_params.get("chamado_id")
        app.state.registro_acesso.registrar(acesso.Abertura(m.email, m.nome, acesso.agora_iso(app.state.relogio()), alvo, tipo, chamado))
        return RedirectResponse(url, status_code=303)


def _equipe_config(app: FastAPI, exemplo: bool) -> list[Membro]:
    """Lista da equipe em Configurações: a da configuração do serviço (``MOODUO_CONSOLE_EQUIPE``); no modo exemplo, a equipe fictícia do protótipo."""
    if exemplo:
        from .telas.exemplo_telas import EQUIPE

        papeis = {"MS": ("vendedor",), "DA": ("vendedor",), "RL": ("implantador", "tecnico"), "PR": ("tecnico",), "CM": ("suporte",), "BC": ("suporte",), "HP": ("admin",)}
        return [Membro(f"{n.lower().replace(' ', '.')}@exemplo.invalid", n, papeis.get(k, ("suporte",))) for k, n in EQUIPE.items()]
    return list(getattr(app.state.identidade.equipe, "_m", {}).values())


def _fabrica_lista(lista, area, membro):
    def rota(request: Request, m: Membro = Depends(membro)):
        return lista(area, request, m)

    rota.__name__ = f"lista_{area}"
    return rota


def _fabrica_ficha(ficha, area, membro):
    def rota(ident: str, request: Request, m: Membro = Depends(membro)):
        return ficha(area, ident, request, m)

    rota.__name__ = f"ficha_{area}"
    return rota


def _pg_lateral(app: FastAPI, m: Membro) -> painel.Pagina:
    visoes = m.visoes or ("vendedor",)
    return painel.Pagina(
        papel=visoes[0], escopo="meus", usuario=m.nome, iniciais=m.iniciais, cargo=cargo(m, visoes[0]),
        papeis=[(k, _ROTULO[k]) for k in visoes], todos=m.admin, fonte=app.state.fonte, hoje=app.state.relogio(),
        exemplo=os.getenv("MOODUO_CONSOLE_DADOS", "").strip().lower() == "exemplo",
    )


def __getattr__(nome: str):  # ``uvicorn mooduo_console.app:app`` cria o app só quando alguém pede
    if nome == "app":
        a = criar_app()
        globals()["app"] = a
        return a
    raise AttributeError(nome)


__all__ = ["criar_app"]
