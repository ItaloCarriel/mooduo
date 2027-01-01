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
from urllib.parse import urlencode
from uuid import UUID
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import AccessError, Filter
from .app import brl, eh_celular, env_of, load_context, render, url_with
from .records import list_page
from .custo_financeiro_lab import revisao_financeira
from .contas_relatorios_selecao import opcoes_selecao, router as _selecao_router

# As visões próprias e seus dois roteadores de relatórios ainda usam
# consultas de detalhe legadas; o direito parcial do painel não as libera.
router = APIRouter(dependencies=[Depends(revisao_financeira)])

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
    if visao == "list" and "recorte" in qp:
        recorte, parceiro, rotulo = _recorte_lista(request)
        pago = recorte == "baixado_mes"
        modelo = "fin.movimento" if pago else MODELO
        titulo = TELAS[papel]["titulo"]
        filtro_padrao = TELAS[papel]["filtro"]
        destino_limpo = url_with(request, recorte=None, parceiro=None, offset=None, f=[filtro_padrao])
        cfg = {"title": titulo, "lista_no_celular": True, "visoes": VISOES, "bulk_buttons": [],
               "extra_domain": lambda req, env: _dominio_painel(env, papel, recorte, parceiro),
               "extra_list_facets": [{"label": rotulo, "kind": "filter", "remove": destino_limpo}],
               "extra_list_hidden": {"recorte": recorte, "parceiro": qp.get("parceiro", ""),
                                     "view": "list", "pd": "1"},
               "no_new": True, "no_io_relatorio": True,
               "report_selected_only": True,
               "report_options": [] if pago else opcoes_selecao(papel)}
        # O recorte já define o lado e permite mostrar movimentos de baixa, mesmo com títulos hoje liquidados.
        filtros = [x for x in qp.getlist("f") if x not in ("contas_pagar", "contas_receber")]
        return list_page(request, modelo, qp.get("q", ""), filtros, qp.get("g", ""), "list",
                         _inteiro(qp.get("offset")), base_lista=request.url.path, cfg_extra=cfg)
    if visao == "list":
        return list_page(request, MODELO, qp.get("q", ""), qp.getlist("f"), qp.get("g", ""), "list",
                         _inteiro(qp.get("offset")), base_lista=request.url.path,
                         cfg_extra={"title": TELAS[papel]["titulo"], "lista_no_celular": True, "visoes": VISOES,
                                    "bulk_buttons": [],
                                    "report_selected_only": True,
               "report_options": opcoes_selecao(papel)})
    from ..addons.mooduo_fatura.servico import SITUACOES_TITULO, _hoje, painel_contas, situacao_titulo, titulos_contas

    with env_of(ctx) as env:
        hoje = _hoje(env)
        if visao == "painel":
            dados = painel_contas(env, papel, hoje)
            return render(request, "contas_visoes.html", ctx, modo="painel", papel=papel, tela=TELAS[papel],
                          view="painel", visoes=VISOES, d=dados, brl=brl, detalhe_url=lambda recorte, parceiro=None: _detalhe_url(papel, recorte, parceiro))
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

def _detalhe_url(papel: str, recorte: str, parceiro=None) -> str:
    p = {"view": "list", "pd": "1", "recorte": recorte}
    if recorte == "parceiro":
        p["parceiro"] = str(parceiro) if parceiro else "sem"
    return f"/contas/{papel}?" + urlencode(p)


def _recorte_lista(request: Request):
    from ..addons.mooduo_fatura.servico import RECORTES_PAINEL_CONTAS

    recorte = request.query_params.get("recorte", "")
    if recorte not in RECORTES_PAINEL_CONTAS:
        raise HTTPException(404)
    parceiro = request.query_params.get("parceiro", "")
    parceiro_id = None
    if recorte == "parceiro" and parceiro != "sem":
        try:
            parceiro_id = UUID(parceiro)
        except ValueError as exc:
            raise HTTPException(404) from exc
    return recorte, parceiro_id, RECORTES_PAINEL_CONTAS[recorte]


def _dominio_painel(env, papel, recorte, parceiro_id):
    from ..addons.mooduo_fatura.servico import (
        _hoje, baixas_painel_contas, lado_da_partida, recorte_painel_contas, titulos_contas,
    )

    hoje = _hoje(env)
    if recorte == "baixado_mes":
        # A tabela padrão de movimentos abre os pagamentos/recebimentos (inclusive baixa sem dinheiro,
        # se contabilizada no KPI). Uma baixa dividida em várias parcelas abre um único movimento.
        return Filter.in_("id", {b["pagamento_id"] for b in baixas_painel_contas(env, papel, hoje)})
    titulos = recorte_painel_contas(titulos_contas(env, papel), hoje, recorte, parceiro_id)
    ids = {t["linha_id"] for t in titulos if t["linha_id"]}
    # Títulos legados sem linha vinculada abrem a contrapartida correspondente, nunca os produtos/impostos.
    movimentos = list({t["movimento_id"] for t in titulos if not t["linha_id"]})
    if movimentos:
        dados = env.conn.execute(
            """SELECT l.id, l.debito, l.credito, m.tipo
                 FROM fin_movimento_linha l
                 JOIN fin_movimento m ON m.id=l.movimento_id AND m.company_id=l.company_id
                WHERE l.company_id=%s AND l.movimento_id=ANY(%s)
                  AND l.tipo_linha='contrapartida' AND l.parcela_id IS NULL""",
            (env.company_id, movimentos),
        ).fetchall()
        ids.update(lid for lid, deb, cred, tipo in dados if lado_da_partida(deb, cred, tipo) == papel)
    return Filter.in_("id", ids)


@router.get("/contas/{papel}/painel/detalhe", response_class=HTMLResponse)
def detalhe_do_painel(request: Request, papel: str):
    """Favoritos/links antigos continuam abrindo o mesmo recorte na Lista padrão."""
    if papel not in TELAS:
        raise HTTPException(404)
    recorte, parceiro_id, _ = _recorte_lista(request) if "recorte" in request.query_params else ("aberto", None, "")
    destino = _detalhe_url(papel, recorte, parceiro_id)
    complementos = {k: request.query_params[k] for k in ("q", "offset") if k in request.query_params}
    if complementos:
        destino += "&" + urlencode(complementos)
    return RedirectResponse(destino, status_code=303)



from .contas_relatorios import router as _relatorios_router  # noqa: E402

router.include_router(_relatorios_router)
router.include_router(_selecao_router)

