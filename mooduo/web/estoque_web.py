"""Estoque simples: saldo por item, entrada e saída (com quem lançou e para quem), movimentos e aviso de estoque baixo.

Sem tela genérica do cadastro: o saldo é uma conta sobre os movimentos, então a lista e os formulários são próprios.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_estoque import servico as E
from . import lista_busca as LB

router = APIRouter()


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


FILTROS_ESTOQUE = {"baixo": "Estoque baixo"}
FILTROS_MOVIMENTO = {"entrada": "Entradas", "saida": "Saídas"}


@router.get("/estoque", response_class=HTMLResponse)
def saldo(request: Request, q: str = "", f: list[str] = Query(default=[]), offset: int = 0):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    f = [x for x in f if x in FILTROS_ESTOQUE]
    with env_of(ctx) as env:
        todos = E.listar(env, q=q, so_baixo="baixo" in f, limit=None)
        n_baixos = E.contar_baixos(env)
    from .relatorios_listas import opcoes_estoque

    itens, offset, limit, total = LB.fatiar(todos, offset)
    rotulos = {"baixo": f"Estoque baixo ({n_baixos})" if n_baixos else "Estoque baixo"}
    return render(request, "estoque.html", ctx, itens=itens, q=q, f=f, n_baixos=n_baixos, report_options=opcoes_estoque(),
                  offset=offset, limit=limit, total=total, facets=LB.facetas(request, q, FILTROS_ESTOQUE, f),
                  filter_options=[(k, "situacao", rotulos[k]) for k in FILTROS_ESTOQUE])


@router.get("/estoque/movimentos", response_class=HTMLResponse)
def movimentos(request: Request, item: str = "", q: str = "", f: list[str] = Query(default=[]), offset: int = 0):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    try:
        pid = uuid.UUID(item) if item else None
    except ValueError:
        pid = None
    f = [x for x in f if x in FILTROS_MOVIMENTO]
    with env_of(ctx) as env:
        todos = E.movimentos(env, pid, limit=5000)
    termos = q.lower().split()
    if termos:
        todos = [m for m in todos if all(t in " ".join(str(m.get(k) or "") for k in ("item", "parceiro", "usuario", "motivo")).lower()
                                         for t in termos)]
    if len(f) == 1:
        todos = [m for m in todos if (m["quantidade"] > 0) == (f[0] == "entrada")]
    movs, offset, limit, total = LB.fatiar(todos, offset)
    return render(request, "estoque_movimentos.html", ctx, movs=movs, item=item, q=q, f=f, offset=offset, limit=limit,
                  total=total, facets=LB.facetas(request, q, FILTROS_MOVIMENTO, f),
                  filter_options=[(k, "tipo", v) for k, v in FILTROS_MOVIMENTO.items()])


@router.get("/estoque/lancar", response_class=HTMLResponse)
def lancar_form(request: Request, tipo: str = "saida", item: str = ""):
    env_of, load_context, render, toast = _web()
    ctx = load_context(request)
    tipo = "entrada" if tipo == "entrada" else "saida"
    try:
        pid = uuid.UUID(item)
    except ValueError:
        return RedirectResponse("/estoque", status_code=303)
    with env_of(ctx) as env:
        achado = [i for i in E.listar(env) if i["id"] == pid]
    if not achado:
        toast(request, "error", "Item não encontrado ou inativo.")
        return RedirectResponse("/estoque", status_code=303)
    return render(request, "estoque_lancar.html", ctx, it=achado[0], tipo=tipo, motivos=E.MOTIVOS[tipo], motivos_ajuste=E.MOTIVOS_AJUSTE[tipo])


@router.post("/estoque/lancar")
async def lancar(request: Request):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    tipo = "entrada" if form.get("tipo") == "entrada" else "saida"
    item = str(form.get("item") or "")
    voltar = f"/estoque/lancar?tipo={tipo}&item={item}"
    try:
        pid = uuid.UUID(item)
        parceiro = str(form.get("parceiro") or "")
        qtd = E.quantidade(form.get("quantidade"))
        with env_of(ctx) as env:
            r = E.lancar(env, produto_id=pid, tipo=tipo, quantidade_=qtd, parceiro_id=uuid.UUID(parceiro) if parceiro else None,
                         motivo=str(form.get("motivo") or "") or None, observacao=str(form.get("observacao") or ""),
                         motivo_ajuste=str(form.get("motivo_ajuste") or "") or None,
                         custo_unitario=E.custo_informado(form.get("custo_unitario")) if tipo == "entrada" else None,
                         vencimento=E.vencimento_informado(form.get("vencimento")) if tipo == "entrada" else None)
    except (E.EstoqueErro, ValueError) as exc:
        toast(request, "error", str(exc) if isinstance(exc, E.EstoqueErro) else "Confira os dados do lançamento.")
        return RedirectResponse(voltar, status_code=303)
    rotulo = "Entrada" if tipo == "entrada" else "Saída"
    if r["baixo"]:
        toast(request, "info", f"{rotulo} registrada. Estoque baixo: {r['produto']} está com {E.qtd_texto(r['saldo'])} (mínimo {E.qtd_texto(r['minimo'])}).")
    else:
        toast(request, "success", f"{rotulo} registrada. {r['produto']} está com {E.qtd_texto(r['saldo'])}.")
    return RedirectResponse("/estoque", status_code=303)
