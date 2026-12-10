"""Telas Contas a pagar e Contas a receber (``/contas/pagar`` e ``/contas/receber``).

Mostram as linhas do diário (Itens de diário) do Financeiro, com a mesma lista, o mesmo kanban, os mesmos filtros e a
mesma busca, e com o filtro "Contas a pagar" (ou "Contas a receber") já aplicado. Os dados e as regras vêm de
``records.list_page`` (filtro ``contas_pagar``/``contas_receber``, que usa ``servico.linhas_em_aberto``): nada é copiado
aqui. A tela própria é só o endereço e o filtro de partida.

Nativas, como os tiles A Pagar e A Receber: não dependem de módulo instalado. O acesso é o do Financeiro (o mesmo grupo
que mostra o tile): quem não tem acesso recebe 403.

Ponto de extensão para painéis, relatórios e filtros próprios das telas: ``_pagina`` (antes de ``list_page``). O
ajuste da lista por app já existe em ``records.LISTAS_POR_APP``, se for preciso.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import AccessError
from .app import env_of, load_context, url_with
from .records import list_page

router = APIRouter()

MODELO = "fin.movimento_linha"
TELAS = {
    "pagar": {"titulo": "Contas a pagar", "filtro": "contas_pagar"},
    "receber": {"titulo": "Contas a receber", "filtro": "contas_receber"},
}


def _inteiro(texto: str | None) -> int:
    try:
        return max(0, int(texto or 0))
    except ValueError:
        return 0


def _pagina(request: Request, papel: str):
    ctx = load_context(request)
    with env_of(ctx) as env:
        if not env.acesso.app_visivel("financeiro"):          # mesmo controle do tile: sem o Financeiro, sem a tela
            raise AccessError("Sem acesso ao Financeiro. Peça a um administrador o grupo do Financeiro.")
    qp = request.query_params
    if "f" not in qp and "pd" not in qp:                      # abre com o filtro padrão; se a pessoa tirar, não volta sozinha
        return RedirectResponse(url_with(request, f=TELAS[papel]["filtro"], pd="1"), status_code=303)
    return list_page(request, MODELO, qp.get("q", ""), qp.getlist("f"), qp.get("g", ""), qp.get("view"),
                     _inteiro(qp.get("offset")), base_lista=request.url.path)


@router.get("/contas/pagar", response_class=HTMLResponse)
def contas_a_pagar(request: Request):
    return _pagina(request, "pagar")


@router.get("/contas/receber", response_class=HTMLResponse)
def contas_a_receber(request: Request):
    return _pagina(request, "receber")
