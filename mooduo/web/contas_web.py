"""Telas Contas a pagar e Contas a receber (``/contas/pagar`` e ``/contas/receber``).

Três visões, com alternância no topo e a última escolha lembrada na sessão (por tela):
- ``view=list``: a lista genérica dos itens de diário (``records.list_page``, filtro ``contas_pagar``/
  ``contas_receber`` via ``servico.linhas_em_aberto``), com busca, filtros, paginação e botão Pagar/Receber;
  no celular a lista também aparece (cartões pelo CSS), como em Vendas.
- ``view=kanban``: cartões dos títulos em aberto agrupados por situação (vencidos, vence hoje, parciais,
  a vencer), colunas roláveis na horizontal; clique abre a linha do título. Somente leitura: baixar continua
  pelo botão da lista ou da ficha.
- ``view=painel``: indicadores do lado (total em aberto, vencido, próximos 7/30 dias, baixado no mês,
  faixas de vencimento e maiores parceiros), calculados de ``servico.painel_contas``.

Nativas, como os tiles A Pagar e A Receber: não dependem de módulo instalado. O acesso é o do Financeiro (o mesmo
grupo que mostra o tile): quem não tem acesso recebe 403 em qualquer visão.
"""

from __future__ import annotations

import unicodedata
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import AccessError
from .app import brl, eh_celular, env_of, load_context, render, url_with
from .records import list_page

router = APIRouter()

MODELO = "fin.movimento_linha"
VISOES = ("list", "kanban", "painel")
TELAS = {
    "pagar": {"titulo": "Contas a pagar", "filtro": "contas_pagar", "acao": "Pagar", "baixado": "Pago no mês",
              "maiores": "Maiores credores"},
    "receber": {"titulo": "Contas a receber", "filtro": "contas_receber", "acao": "Receber",
                "baixado": "Recebido no mês", "maiores": "Maiores devedores"},
}


def _inteiro(texto: str | None) -> int:
    try:
        return max(0, int(texto or 0))
    except ValueError:
        return 0


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)).lower()


def _visao(request: Request, papel: str) -> str:
    """Visão pedida, ou a última escolhida nesta tela; sem escolha, lista no computador e kanban no celular."""
    pedida = request.query_params.get("view")
    chave = f"contas_{papel}_view"
    if pedida in VISOES:
        request.session[chave] = pedida
        return pedida
    guardada = request.session.get(chave)
    if guardada in VISOES:
        return guardada
    return "kanban" if eh_celular(request) else "list"


def _pagina(request: Request, papel: str):
    ctx = load_context(request)
    with env_of(ctx) as env:
        if not env.acesso.app_visivel("financeiro"):          # mesmo controle do tile: sem o Financeiro, sem a tela
            raise AccessError("Sem acesso ao Financeiro. Peça a um administrador o grupo do Financeiro.")
    qp = request.query_params
    if "f" not in qp and "pd" not in qp:                      # abre com o filtro padrão; se a pessoa tirar, não volta sozinha
        return RedirectResponse(url_with(request, f=TELAS[papel]["filtro"], pd="1"), status_code=303)
    visao = _visao(request, papel)
    if visao == "list":
        return list_page(request, MODELO, qp.get("q", ""), qp.getlist("f"), qp.get("g", ""), "list",
                         _inteiro(qp.get("offset")), base_lista=request.url.path,
                         cfg_extra={"title": TELAS[papel]["titulo"], "lista_no_celular": True, "visoes": VISOES})
    from ..addons.mooduo_fatura.servico import SITUACOES_TITULO, _hoje, painel_contas, situacao_titulo, titulos_contas

    with env_of(ctx) as env:
        hoje = _hoje(env)
        if visao == "painel":
            dados = painel_contas(env, papel, hoje)
            return render(request, "contas_visoes.html", ctx, modo="painel", papel=papel, tela=TELAS[papel],
                          view="painel", visoes=VISOES, d=dados, brl=brl)
        titulos = titulos_contas(env, papel)
    q = _sem_acento(qp.get("q", "").strip())
    if q:
        titulos = [t for t in titulos if q in _sem_acento(t["parceiro_nome"]) or q in _sem_acento(t["documento"])]
    colunas = []
    for chave, rotulo in SITUACOES_TITULO:
        do_grupo = [t for t in titulos if situacao_titulo(t, hoje) == chave]
        colunas.append({"chave": chave, "rotulo": rotulo, "titulos": do_grupo,
                        "total": brl(sum((t["saldo"] for t in do_grupo), Decimal("0")))})
    return render(request, "contas_visoes.html", ctx, modo="kanban", papel=papel, tela=TELAS[papel],
                  view="kanban", visoes=VISOES, colunas=colunas, hoje=hoje, q=qp.get("q", ""), brl=brl)


@router.get("/contas/pagar", response_class=HTMLResponse)
def contas_a_pagar(request: Request):
    return _pagina(request, "pagar")


@router.get("/contas/receber", response_class=HTMLResponse)
def contas_a_receber(request: Request):
    return _pagina(request, "receber")
