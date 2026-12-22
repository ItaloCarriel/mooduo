"""Retaguarda das campanhas do catálogo; não realiza vendas ou pagamentos."""
from __future__ import annotations

from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_catalogo.promocoes_models import SITUACOES, dominio_situacao
from ..orm import Filter
from .records import CONFIG

router = APIRouter()
BASE = "/catalogo/promocoes"
MODELO = "catalogo.promocao"


def botoes(rec):
    saida = []
    if rec.estado == "rascunho":
        saida.append({"label": "Agendar", "method": "post", "primary": True, "url": f"{BASE}/{rec.id}/liberar"})
    elif rec.estado == "pausada":
        saida.append({"label": "Reativar", "method": "post", "primary": True, "url": f"{BASE}/{rec.id}/liberar"})
    elif rec.estado == "liberada":
        saida.append({"label": "Pausar", "method": "post", "url": f"{BASE}/{rec.id}/pausar"})
    if rec.estado in {"liberada", "pausada"}:
        saida.append({"label": "Encerrar", "method": "post", "url": f"{BASE}/{rec.id}/encerrar",
                      "confirm": "A promoção deixará de ser válida para novas vendas."})
    return saida


CONFIG[MODELO]["flow_buttons"] = botoes
CONFIG[MODELO]["painel_url"] = BASE + "/painel"


def _ctx(request):
    from .app import load_context
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return ctx


@router.post(BASE + "/{rid:uuid}/{acao}")
def transicionar(request: Request, rid: UUID, acao: str):
    from .app import env_of, friendly_error, toast
    ctx = _ctx(request)
    destino = {"liberar": "liberada", "pausar": "pausada", "encerrar": "encerrada"}.get(acao)
    if not destino:
        raise HTTPException(404)
    try:
        with env_of(ctx) as env:
            rec = env[MODELO].browse(rid)
            if not rec or rec.company_id != env.company_id:
                raise HTTPException(404)
            rec.transicionar(destino)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        toast(request, "success", "Situação atualizada.")
    return RedirectResponse(f"{BASE}/{rid}", status_code=303)


CANAIS = (("", "Todos"), ("pdv", "PDV"), ("vendas", "Vendas"), ("ecommerce", "E-commerce"))


@router.get(BASE + "/painel", response_class=HTMLResponse)
def painel(request: Request, estado: str = "", canal: str = ""):
    from .app import env_of, render
    ctx = _ctx(request)
    if estado not in dict(SITUACOES):
        estado = ""
    if canal not in dict(CANAIS):
        canal = ""
    with env_of(ctx) as env:
        m = env[MODELO]
        env.acesso.exigir(MODELO, "read")
        base = Filter.eq("company_id", env.company_id)
        if canal:
            base = Filter.and_(base, Filter.eq("canal_" + canal, True))
        recorte = Filter.and_(base, dominio_situacao(estado)) if estado else base
        total = m.search_count(recorte)
        def link(s="", c="", view="list"):
            f = (["prom_" + s] if s else []) + (["canal_" + c] if c else [])
            return BASE + "?" + urlencode([("view", view), *(("f", x) for x in f)])

        cards = [{"titulo": "Campanhas", "valor": total, "sub": "", "href": link(estado, canal), "tom": "destaque"}]
        itens = []
        for s, lbl in SITUACOES:
            n = m.search_count(Filter.and_(recorte, dominio_situacao(s)))
            href = link(s, canal) if not estado or estado == s else None
            itens.append({"rotulo": lbl, "valor": n, "numero": n, "pct": 100*n/total if total else 0, "href": href})
            if s in {"ativa", "agendada", "encerrada"}:
                cards.append({"titulo": lbl + "s", "valor": n, "sub": "", "href": href,
                              "tom": "bom" if s == "ativa" else "info"})
        canais = []
        for c, lbl in CANAIS[1:]:
            n = m.search_count(Filter.and_(recorte, Filter.eq("canal_" + c, True)))
            canais.append({"rotulo": lbl, "valor": n, "numero": n, "pct": 100*n/total if total else 0,
                           "href": link(estado, c) if not canal or canal == c else None})
    return render(request, "painel_modulos.html", ctx, titulo="Promoções", painel_url=BASE + "/painel",
                  lista_url=link(estado, canal), kanban_url=link(estado, canal, "kanban"),
                  filtros=[{"nome": "estado", "rotulo": "Situação", "valor": estado,
                            "opcoes": [("", "Todas"), *SITUACOES]},
                           {"nome": "canal", "rotulo": "Canal", "valor": canal, "opcoes": CANAIS}],
                  cards=cards, graficos=[{"titulo": "Campanhas por situação", "tipo": "barra", "itens": itens},
                                         {"titulo": "Campanhas por canal", "tipo": "barra", "itens": canais}],
                  atalhos=[])
