"""Relatórios contábeis do Financeiro: DRE, balanço, caixa, balancete e razão."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_financeiro import relatorios as R
from .app import env_of, load_context, render, templates, toast

from .custo_financeiro_lab import revisao_financeira

router = APIRouter(dependencies=[Depends(revisao_financeira)])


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


# ------------------------------------------------------------------ só apresentação da folha
# O que vem de relatorios.py não muda (valores, ordem das contas, conferências). Aqui as linhas ganham id, pai e tipo
# para a folha abrir e fechar, e o balanço leva o total para o fim de cada seção, como no Odoo.
_SECOES_BALANCO = {"Ativo": ("ativo", "Total do ativo"), "Passivo": ("passivo", "Total do passivo"),
                   "Patrimônio líquido": ("pl", None)}


def _com_pai(linhas: list[dict], base: tuple[int, str] | None = None) -> None:
    """Dá id e pai às linhas de grupo e conta pelo nível (o grupo vem antes das suas contas)."""
    pilha: list[tuple[int, str]] = [base] if base else []
    pref = base[1] if base else "r"
    for i, ln in enumerate(linhas):
        if ln.get("pai") or ln.get("id") or ln.get("tipo") in ("subtotal", "final", "diferenca", "bloco"):
            continue
        while pilha and pilha[-1][0] >= ln["nivel"]:
            pilha.pop()
        ln["id"] = f"{ln['classe'][0]}:{pref}:{i}"
        ln["pai"] = pilha[-1][1] if pilha else None
        if ln["classe"] == "grupo":
            pilha.append((ln["nivel"], ln["id"]))


def _marcar_filhos(linhas: list[dict]) -> None:
    com_filhos = {ln["pai"] for ln in linhas if ln.get("pai")}
    for ln in linhas:
        ln["tem_filhos"] = ln.get("id") in com_filhos
        ln.setdefault("oculto", False)


def _balanco_visual(linhas: list[dict]) -> list[dict]:
    saida: list[dict] = []
    pendente: dict | None = None            # total da seção que fecha quando a próxima começa
    secao = None
    pilha_base: tuple[int, str] | None = None
    bloco: list[dict] = []

    def fechar_bloco() -> None:
        nonlocal bloco
        _com_pai(bloco, pilha_base)
        saida.extend(bloco)
        bloco = []

    for ln in linhas:
        nome, nivel, classe = ln["nome"], ln["nivel"], ln["classe"]
        if classe == "total" and nivel == 0 and nome in _SECOES_BALANCO:
            fechar_bloco()
            if pendente:
                saida.append(pendente)
                pendente = None
            secao, titulo_total = _SECOES_BALANCO[nome]
            pilha_base = (0, f"b:{secao}")
            saida.append({**ln, "tipo": "bloco", "id": f"b:{secao}", "pai": None, "valores": [None] * len(ln["valores"]),
                          "contas": []})
            if titulo_total:
                pendente = {**ln, "nome": titulo_total, "tipo": "subtotal", "id": f"t:{secao}", "pai": None}
        elif classe == "total" and nome == "Total do patrimônio líquido":
            fechar_bloco()
            saida.append({**ln, "tipo": "subtotal", "id": "t:pl", "pai": None})
        elif classe == "total" and nome.startswith("Total do passivo e do patrimônio"):
            saida.append({**ln, "tipo": "final", "id": "t:final", "pai": None})
        elif classe == "total" and nome == "Diferença de balanço":
            saida.append({**ln, "tipo": "diferenca", "id": "t:diferenca", "pai": None})
        elif classe == "total":                                  # resultados anteriores não encerrados e o corrente
            bloco.append({**ln, "tipo": "conta", "classe": "conta"})
        else:
            bloco.append({**ln, "tipo": classe})
    fechar_bloco()
    _marcar_filhos(saida)
    return saida


def _balancete_visual(linhas: list[dict]) -> list[dict]:
    saida, quadro = [], []
    for ln in linhas:
        if ln.get("quadro") == "compensacao":                   # quadro à parte, depois do total do período
            if ln["classe"] == "total" and not quadro:
                quadro.append({**ln, "tipo": "bloco", "id": "b:comp", "pai": None, "contas": []})
            elif ln["classe"] == "total":
                quadro.append({**ln, "tipo": "subtotal", "id": "t:comp", "pai": None})
            else:
                quadro.append({**ln, "tipo": ln["classe"]})
        elif ln["classe"] == "total":                           # Total do período e os totais dos saldos (D e C)
            ident = "t:total" if ln["nome"] == "Total do período" else f"t:saldos:{len(saida)}"
            saida.append({**ln, "tipo": "final", "id": ident, "pai": None})
        else:
            saida.append({**ln, "tipo": ln["classe"]})
    arvore = [ln for ln in saida if ln["tipo"] != "final"]
    _com_pai(arvore)
    _com_pai([ln for ln in quadro if ln["tipo"] not in ("bloco", "subtotal")], (0, "b:comp"))
    saida.extend(quadro)
    _marcar_filhos(saida)
    return saida


def _visual(doc: dict) -> dict:
    """Prepara as linhas para a folha (tela e PDF) sem mexer nos números."""
    if doc["chave"] == "balanco":
        doc["linhas"] = _balanco_visual(doc["linhas"])
    elif doc["chave"] == "balancete":
        doc["linhas"] = _balancete_visual(doc["linhas"])
    return doc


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
    _visual(doc)
    modelo = "financeiro_dre.html" if chave == "dre" else "financeiro_relatorio.html"
    return render(request, modelo, ctx, doc=doc, f=f, pdf=_pdf_url(request, doc))


def _pdf(request: Request, chave: str):
    ctx, doc, _f = _doc(request, chave)
    _visual(doc)
    from ..addons.mooduo_settings.relatorio import COR_PRIMARIA, layout_efetivo, tinta

    with env_of(ctx) as env:
        cor = layout_efetivo(env).get("cor_primaria") or COR_PRIMARIA
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", cor or ""):
        cor = COR_PRIMARIA
    html = templates.get_template("financeiro_relatorio_pdf.html").render(
        doc=doc, cor=cor, tinta=tinta(cor), empresa=ctx["active_company"])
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
