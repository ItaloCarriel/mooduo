"""Relatórios contábeis do Financeiro: DRE, balanço, caixa, balancete e razão."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_financeiro import relatorios as R
from .app import env_of, load_context, render, templates, toast

router = APIRouter()


def num_cont(v) -> str:
    """Número do relatório sem o R$ (a coluna já diz que é em reais). Negativo fica entre parênteses."""
    if v is None or v == "":
        return ""
    try:
        n = Decimal(v)
    except (InvalidOperation, TypeError, ValueError):
        return str(v)
    n = n.quantize(Decimal("0.01"), ROUND_HALF_UP)       # meio centavo sobe, como no resto do sistema
    txt = f"{abs(n):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"({txt})" if n < 0 else txt                  # zero arredondado não leva parênteses


def pct_cont(v) -> str:
    if v is None:
        return "—"
    txt = f"{abs(Decimal(v)):,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"({txt}%)" if Decimal(v) < 0 else f"{txt}%"


templates.env.filters["num_cont"] = num_cont
templates.env.filters["pct_cont"] = pct_cont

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


def _uuid(valor: str | None) -> uuid.UUID | None:
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return uuid.UUID(texto)
    except ValueError:
        return None


def _filtros(request: Request, chave: str) -> dict:
    """Filtros da tela. O atalho de período (mês, trimestre, ano…) manda nas datas; sem atalho nem datas, ano até hoje."""
    q = request.query_params
    if chave == "balanco":                      # posição numa data: não há período
        periodo, ate = "personalizado", _data(q.get("ate")) or dt.date.today()
        de = dt.date(ate.year, 1, 1)
    else:
        periodo = q.get("periodo") or ("personalizado" if (q.get("de") or q.get("ate")) else "ano_hoje")
        datas = R.periodo_por_atalho(periodo)
        if datas is None:
            periodo = "personalizado"
            datas = R.periodo(_data(q.get("de")), _data(q.get("ate")))
        de, ate = datas
    f = {
        "periodo": periodo, "de": de, "ate": ate,
        "comparar": q.get("comparar") if q.get("comparar") in ("anterior", "ano", "mensal") else "",
        "detalhe": q.get("detalhe") if q.get("detalhe") in ("resumo", "grupos", "contas") else "grupos",
        "rascunho": q.get("rascunho") == "1",
        "diarios": [d for d in (_uuid(x) for x in q.getlist("diario")) if d],
        "conta": _uuid(q.get("conta")) if chave == "razao" else None,
    }
    f["av"] = (q.get("av") != "nao") if not f["comparar"] else (q.get("av") == "sim")
    if chave == "balanco":
        f["posicoes"] = _posicoes(f)
    return f


def _posicoes(f: dict) -> list[tuple[str, str, bool]]:
    """Atalhos de data do balanço: hoje e o fim do mês, do trimestre e do ano anteriores."""
    hoje = dt.date.today()
    mes = R.periodo_por_atalho("mes_anterior", hoje)[1]
    tri = R.periodo_por_atalho("trimestre_anterior", hoje)[1]
    ano = R.periodo_por_atalho("ano_anterior", hoje)[1]
    extra = ("&rascunho=1" if f["rascunho"] else "") + "".join(f"&diario={d}" for d in f["diarios"])
    itens = [("Hoje", hoje), ("Fim do mês anterior", mes), ("Fim do trimestre anterior", tri), ("Fim do ano anterior", ano)]
    return [(nome, f"/financeiro/relatorios/balanco?ate={d.isoformat()}{extra}", d == f["ate"]) for nome, d in itens]


def _doc(request: Request, chave: str):
    f = _filtros(request, chave)
    ctx = load_context(request)
    with env_of(ctx) as env:
        comum = {"diarios": f["diarios"] or None, "rascunho": f["rascunho"]}
        if chave == "razao":
            doc = R.montar_razao(env, f["de"], f["ate"], f["conta"], **comum)
        elif chave == "dre":
            doc = R.montar_dre(env, f["de"], f["ate"], comparar=f["comparar"], detalhe=f["detalhe"], av=f["av"], **comum)
        else:
            doc = _MONTAR[chave](env, f["de"], f["ate"], **comum)
        f["diarios_opcoes"] = [(str(d.id), f"{d.codigo} {d.nome}".strip())
                               for d in env["fin.diario"].search(order="codigo", limit=500)]
    f["periodos"] = R.PERIODOS
    return ctx, doc, f


def _pdf_url(request: Request, doc: dict) -> str:
    return f"/financeiro/relatorios/{doc['chave']}.pdf" + (f"?{request.url.query}" if request.url.query else "")


def _pagina(request: Request, chave: str):
    ctx, doc, f = _doc(request, chave)
    modelo = "financeiro_dre.html" if chave == "dre" else "financeiro_relatorio.html"
    return render(request, modelo, ctx, doc=doc, f=f, pdf=_pdf_url(request, doc))


def _pdf(request: Request, chave: str):
    ctx, doc, _f = _doc(request, chave)
    from ..addons.mooduo_settings.relatorio import COR_PRIMARIA, layout_efetivo, tinta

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
    # nome com acento (Balanço, Razão) vai em filename* (RFC 6266); o filename simples é a versão sem acento
    simples = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().replace('"', "")
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{simples}\"; filename*=UTF-8''{quote(nome)}",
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
