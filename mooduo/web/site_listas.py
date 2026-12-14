"""Listas do Site com a barra padrão das listas (texto, filtros, agrupar e favoritos).

Usa a lista genérica (``records.list_page``) sem mexer no motor de busca: cada modelo entra em ``CONFIG`` e ganha
só as rotas de leitura (lista, abrir e exportar). Criar, mudar endereço, menu e redirecionamento continuam no
serviço do site; o ``bloqueio`` devolve para a tela certa qualquer outro caminho da lista genérica.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter
from .records import CONFIG, form_open, list_page

router = APIRouter()

SITES = "/site/sites"
PAGINAS = "/site/conteudo/paginas"
MENSAGENS = "/site/envios"                   # o mesmo endereço do menu do app (Site > Mensagens)
REDIRECIONAMENTOS = "/site/redirecionamentos"


def _cfg(base, title, one, plural, new_label, **extra) -> dict:
    cfg = {"base": base, "title": title, "one": one, "plural": plural, "app": "site",
           "new_title": f"Nova {one}", "new_label": new_label, "female": True,
           "empty_title": f"Nenhuma {one} ainda.", "empty_text": "",
           "archive_one": "some das listas, mas o histórico continua salvo.",
           "archive_many": "Os registros selecionados somem das listas, mas o histórico continua salvo.",
           "default_view": "list", "view_key": base.strip("/").replace("/", "_"), "clean": None, "share_setting": None,
           "no_archive": True}
    cfg.update(extra)
    return cfg


def _so_leitura(volta: str, base: str, *, abrir: bool = False):
    """Lista genérica só para ler: lista, exportar e o modelo de exportação (e abrir o registro, quando ``abrir``).
    O resto volta para a tela do site."""
    def bloqueio(request: Request, ctx: dict):
        caminho = request.url.path.rstrip("/")
        if request.method == "GET" and caminho == base:
            return None
        if abrir and request.method == "GET" and caminho.startswith(base + "/"):
            try:
                uuid.UUID(caminho[len(base) + 1:])
            except ValueError:
                pass
            else:
                return None
        if request.method == "POST" and caminho in (base + "/exportar", base + "/modelo"):
            return None
        return RedirectResponse(volta, status_code=303)
    return bloqueio


def _site_da_empresa_ativa(_request: Request, env):
    return Filter.eq("company_id", env.company_id) if env.company_id else Filter.in_("id", [])


def _bloqueio_sites(request: Request, _ctx: dict):
    if request.method == "GET" and request.url.path.rstrip("/") == SITES:
        return None
    return RedirectResponse(SITES, status_code=303)


CONFIG["site.site"] = _cfg(
    SITES, "Sites", "site", "sites", "", female=False, default_view="kanban",
    active_field=None, no_new=True, no_io=True, somente_leitura=True,
    create_choices=[("Gerenciar site", "/site")], extra_domain=_site_da_empresa_ativa,
    empty_title="Nenhum site nesta empresa.",
    empty_text="Em Gerenciar site, escolha um modelo e crie o site desta empresa.",
    bloqueio=_bloqueio_sites)


@router.get(SITES, response_class=HTMLResponse)
def _lista_sites(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                 view: str | None = None, offset: int = 0):
    return list_page(request, "site.site", q, f, g, view, offset)


@router.get(SITES + "/{rid:uuid}")
def _abrir_site(request: Request, rid: uuid.UUID):
    from .site_web import _web

    env_of, load_context, _render, _toast = _web()
    with env_of(load_context(request)) as env:
        if not env["site.site"].search(
                Filter.and_(Filter.eq("id", rid), _site_da_empresa_ativa(request, env)), limit=1):
            raise HTTPException(status_code=404)
    return RedirectResponse("/site", status_code=303)


CONFIG["site.pagina"] = _cfg(
    PAGINAS, "Páginas do site", "página", "páginas", "Nova página", active_field="ativo", default_view="kanban",
    empty_title="Nenhuma página nesta empresa.",
    empty_text="As páginas nascem do modelo do site ou em Site > Nova página.",
    bloqueio=_so_leitura("/site", PAGINAS))


def _periodo_mensagens(request: Request, env):
    """"Últimos 7 dias" e "Últimos 30 dias": no mesmo grupo valem como OU, então os dois juntos = 30 dias."""
    marcados = set(request.query_params.getlist("f"))
    dias = 30 if "ultimos_30" in marcados else (7 if "ultimos_7" in marcados else None)
    if dias is None:
        return Filter.TRUE
    return Filter.ge("criado_em", dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=dias))


CONFIG["site.envio"] = _cfg(
    MENSAGENS, "Mensagens do site", "mensagem", "mensagens", "", active_field=None, no_new=True,
    somente_leitura=True, extra_domain=_periodo_mensagens,
    empty_title="Nenhuma mensagem do formulário ainda.",
    empty_text="As mensagens enviadas pelo formulário do site aparecem aqui.",
    bloqueio=_so_leitura(MENSAGENS, MENSAGENS, abrir=True))


def _abrir_mensagem(request: Request, rid: uuid.UUID):
    return form_open(request, "site.envio", rid)


def _rotas_leitura(model: str, base: str, abrir=None):
    """Lista, abrir e exportar. Sem criar, salvar nem arquivar pela lista genérica."""
    from .io_dados import baixar_exportacao, gravar_modelo

    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def exportar(request: Request):
        return await baixar_exportacao(request, model)

    async def modelo(request: Request):
        return await gravar_modelo(request, model)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/exportar", exportar, methods=["POST"])
    router.add_api_route(base + "/modelo", modelo, methods=["POST"])
    if abrir is not None:
        router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)


def _abrir_pagina(request: Request, rid: uuid.UUID):
    """Abrir a página na lista leva ao editor (as regras de endereço, menu e redirecionamento ficam lá)."""
    return RedirectResponse(f"/site/paginas/{rid}", status_code=303)


@router.get(PAGINAS + "/novo")
def _nova_pagina(request: Request):
    return RedirectResponse("/site#nova-pagina", status_code=303)


CONFIG["site.redirecionamento"] = _cfg(
    REDIRECIONAMENTOS, "Redirecionamentos", "redirecionamento", "redirecionamentos", "Novo redirecionamento",
    active_field="ativo", female=False, new_title="Novo redirecionamento",
    empty_title="Nenhum redirecionamento ainda.",
    empty_text="Quando o endereço de uma página muda, o antigo passa a levar ao novo sozinho. "
               "Aqui você também cria um à mão.",
    bloqueio=_so_leitura("/site", REDIRECIONAMENTOS))


# ----------------------------------------------------------------------------- redirecionamento: novo e editar
def _tela_redirecionamento(request: Request, rid: uuid.UUID | None):
    from ..addons.mooduo_website.servico import site_da_empresa
    from .site_web import _web

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        if not site:
            return RedirectResponse("/site", status_code=303)
        redir = None
        if rid:
            redir = env["site.redirecionamento"].browse([rid])
            if not redir or redir.site_id != site.id:
                return RedirectResponse(REDIRECIONAMENTOS, status_code=303)
        pagina = env["site.pagina"].browse([redir.pagina_id]) if redir and redir.pagina_id else None
        return render(request, "site_redirecionamento.html", ctx, site=site, redir=redir,
                      pagina_nome=pagina.nome if pagina else "", base=REDIRECIONAMENTOS)


@router.get(REDIRECIONAMENTOS + "/novo", response_class=HTMLResponse)
def _novo_redirecionamento(request: Request):
    return _tela_redirecionamento(request, None)


def _abrir_redirecionamento(request: Request, rid: uuid.UUID):
    return _tela_redirecionamento(request, rid)


@router.post(REDIRECIONAMENTOS + "/novo")
def _criar_redirecionamento(request: Request, origem: str = Form(""), destino: str = Form(""),
                            tipo: str = Form("301")):
    from ..addons.mooduo_website.servico import SiteErro, criar_redirecionamento
    from .site_web import _web

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            redir = criar_redirecionamento(env, origem, destino, tipo)
            rid = redir.id
    except (SiteErro, ValueError) as exc:
        toast(request, "error", str(exc))
        return RedirectResponse(REDIRECIONAMENTOS + "/novo", status_code=303)
    toast(request, "success", "Redirecionamento criado.")
    return RedirectResponse(f"{REDIRECIONAMENTOS}/{rid}", status_code=303)


@router.post(REDIRECIONAMENTOS + "/{rid:uuid}")
def _salvar_redirecionamento(request: Request, rid: uuid.UUID, origem: str = Form(""), destino: str = Form(""),
                             tipo: str = Form("301"), ativo: str = Form("")):
    from ..addons.mooduo_website.servico import atualizar_redirecionamento
    from .site_web import _agir

    return _agir(request, lambda env: atualizar_redirecionamento(env, rid, origem, destino, tipo, ativo == "1"),
                 "Redirecionamento salvo.", f"{REDIRECIONAMENTOS}/{rid}")


@router.post(REDIRECIONAMENTOS + "/{rid:uuid}/excluir")
def _excluir_redirecionamento(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_website.servico import excluir_redirecionamento
    from .site_web import _agir

    return _agir(request, lambda env: excluir_redirecionamento(env, rid), "Redirecionamento excluído.",
                 REDIRECIONAMENTOS)


_rotas_leitura("site.pagina", PAGINAS, _abrir_pagina)
_rotas_leitura("site.envio", MENSAGENS, _abrir_mensagem)
_rotas_leitura("site.redirecionamento", REDIRECIONAMENTOS, _abrir_redirecionamento)
