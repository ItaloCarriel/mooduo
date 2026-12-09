"""Telas Contas a pagar e Contas a receber (fase 1): a lista dos títulos em aberto, com filtros próprios.

Nativas, como os tiles A Pagar e A Receber: não dependem de módulo instalado. O acesso é o do Financeiro (o mesmo grupo
que mostra o tile): quem não tem acesso recebe 403. Pagar e Boleto continuam no Financeiro; a tela mostra o título e o
link leva à lista do Financeiro, onde fica a ação. A regra de "em aberto" está em ``mooduo_fatura.contas_abertas``.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .. import clock
from ..addons.mooduo_fatura import contas_abertas as CA
from ..orm import AccessError
from .app import env_of, load_context, render, url_with

router = APIRouter()

TELAS = {
    "pagar": {"titulo": "Contas a pagar", "financeiro": "/financeiro/lancamentos?f=contas_pagar", "acao": "Pagar"},
    "receber": {"titulo": "Contas a receber", "financeiro": "/financeiro/lancamentos?f=contas_receber", "acao": "Receber"},
}


def _inteiro(texto: str | None) -> int:
    try:
        return max(0, int(texto or 0))
    except ValueError:
        return 0


def _facetas(request: Request, filtros: dict, parceiros: list) -> list[dict]:
    """Filtros aplicados, cada um com o link para tirar só ele (como a barra de busca do Odoo)."""
    out = []
    if filtros["q"]:
        out.append({"label": filtros["q"], "kind": "text", "remove": url_with(request, q=None, offset=None)})
    rotulos_v = dict(CA.VENCIMENTOS)
    if filtros["venc"] in rotulos_v:
        out.append({"label": rotulos_v[filtros["venc"]], "kind": "filter",
                    "remove": url_with(request, venc=None, offset=None)})
    rotulos_s = dict(CA.SITUACOES)
    if filtros["sit"] in rotulos_s:
        out.append({"label": rotulos_s[filtros["sit"]], "kind": "filter", "remove": url_with(request, sit=None, offset=None)})
    nomes = dict(parceiros)
    if filtros["parceiro"] in nomes:
        out.append({"label": nomes[filtros["parceiro"]], "kind": "filter",
                    "remove": url_with(request, parceiro=None, offset=None)})
    return out


def _pagina(request: Request, papel: str) -> HTMLResponse:
    ctx = load_context(request)
    filtros = {"venc": request.query_params.get("venc", ""), "sit": request.query_params.get("sit", ""),
               "parceiro": request.query_params.get("parceiro", ""), "q": request.query_params.get("q", "")}
    offset = _inteiro(request.query_params.get("offset"))
    with env_of(ctx) as env:
        if not env.acesso.app_visivel("financeiro"):          # mesmo controle do tile: sem o Financeiro, sem a tela
            raise AccessError("Sem acesso ao Financeiro. Peça a um administrador o grupo do Financeiro.")
        dados = CA.consultar(env, papel, hoje=clock.hoje(env), offset=offset, limite=CA.PAGINA, **filtros)
    tela = TELAS[papel]
    return render(request, "contas_lista.html", ctx, papel=papel, tela=tela, base=request.url.path,
                  filtros=filtros, offset=offset, limite=CA.PAGINA, dados=dados,
                  venc_opcoes=CA.VENCIMENTOS, sit_opcoes=CA.SITUACOES, estados=CA.ESTADOS,
                  facetas=_facetas(request, filtros, dados["parceiros"]))


@router.get("/contas/pagar", response_class=HTMLResponse)
def contas_a_pagar(request: Request):
    return _pagina(request, "pagar")


@router.get("/contas/receber", response_class=HTMLResponse)
def contas_a_receber(request: Request):
    return _pagina(request, "receber")
