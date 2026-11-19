"""Relatórios contábeis do Financeiro: DRE, balanço, caixa, balancete e razão."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_financeiro import relatorios as R
from .app import env_of, load_context, render, toast

router = APIRouter()

_MONTAR = {
    "dre": R.montar_dre,
    "balanco": R.montar_balanco,
    "caixa": R.montar_caixa,
    "balancete": R.montar_balancete,
    "razao": R.montar_razao,
}


def _data(valor: str | None) -> dt.date | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return dt.date.fromisoformat(texto[:10])
    except ValueError:
        return None


def _conta_id(valor: str | None) -> uuid.UUID | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return uuid.UUID(texto)
    except ValueError:
        return None


def _doc(request: Request, chave: str):
    de = _data(request.query_params.get("de"))
    ate = _data(request.query_params.get("ate"))
    de, ate = R.periodo(de, ate)
    conta = _conta_id(request.query_params.get("conta")) if chave == "razao" else None
    ctx = load_context(request)
    with env_of(ctx) as env:
        if chave == "razao":
            doc = R.montar_razao(env, de, ate, conta)
        else:
            doc = _MONTAR[chave](env, de, ate)
    return ctx, doc


def _pdf_url(doc: dict) -> str:
    q = {"de": doc["de"].isoformat(), "ate": doc["ate"].isoformat()}
    if doc.get("conta"):
        q["conta"] = str(doc["conta"]["id"])
    return f"/financeiro/relatorios/{doc['chave']}.pdf?{urlencode(q)}"


def _pagina(request: Request, chave: str):
    ctx, doc = _doc(request, chave)
    return render(request, "financeiro_relatorio.html", ctx, doc=doc, pdf=_pdf_url(doc))


def _pdf(request: Request, chave: str):
    ctx, doc = _doc(request, chave)
    from ..addons.mooduo_settings.relatorio import COR_PRIMARIA, layout_efetivo, tinta
    from .app import templates

    with env_of(ctx) as env:
        cor = layout_efetivo(env).get("cor_primaria") or COR_PRIMARIA
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", cor or ""):
        cor = COR_PRIMARIA
    html = templates.get_template("financeiro_relatorio_pdf.html").render(
        doc=doc, cor=cor, tinta=tinta(cor))
    try:
        from weasyprint import HTML
        conteudo = HTML(string=html).write_pdf()
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", f"Não foi possível gerar o PDF: {exc}")
        return RedirectResponse(f"/financeiro/relatorios/{chave}", status_code=303)
    nome = R.nome_pdf(doc).replace("/", "_")
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{nome}"',
    })


@router.get("/financeiro/relatorios/dre", response_class=HTMLResponse)
def dre(request: Request):
    return _pagina(request, "dre")


@router.get("/financeiro/relatorios/balanco", response_class=HTMLResponse)
def balanco(request: Request):
    return _pagina(request, "balanco")


@router.get("/financeiro/relatorios/caixa", response_class=HTMLResponse)
def caixa(request: Request):
    return _pagina(request, "caixa")


@router.get("/financeiro/relatorios/balancete", response_class=HTMLResponse)
def balancete(request: Request):
    return _pagina(request, "balancete")


@router.get("/financeiro/relatorios/razao", response_class=HTMLResponse)
def razao(request: Request):
    return _pagina(request, "razao")


@router.get("/financeiro/relatorios/{chave}.pdf")
def pdf(request: Request, chave: str):
    if chave not in _MONTAR:
        return RedirectResponse("/financeiro/relatorios/dre", status_code=303)
    return _pdf(request, chave)
