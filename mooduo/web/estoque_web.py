"""Estoque simples: saldo por item, entrada e saída (com quem lançou e para quem), movimentos e aviso de estoque baixo.

Sem tela genérica do cadastro: o saldo é uma conta sobre os movimentos, então a lista e os formulários são próprios.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_estoque import servico as E

router = APIRouter()


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


@router.get("/estoque", response_class=HTMLResponse)
def saldo(request: Request, q: str = "", f: str = ""):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        itens = E.listar(env, q=q, so_baixo=f == "baixo")
        n_baixos = E.contar_baixos(env)
        from .relatorios_listas import opcoes_estoque

        report_options = opcoes_estoque(env)

    return render(request, "estoque.html", ctx, itens=itens, q=q, f=f, n_baixos=n_baixos, report_options=report_options)


@router.get("/estoque/movimentos", response_class=HTMLResponse)
def movimentos(request: Request, item: str = ""):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    try:
        pid = uuid.UUID(item) if item else None
    except ValueError:
        pid = None
    with env_of(ctx) as env:
        movs = E.movimentos(env, pid)
    return render(request, "estoque_movimentos.html", ctx, movs=movs, item=item)


@router.get("/estoque/lancar", response_class=HTMLResponse)
def lancar_form(request: Request, tipo: str = "saida", item: str = ""):
    env_of, load_context, render, toast = _web()
    ctx = load_context(request)
    tipo = "entrada" if tipo == "entrada" else "saida"
    try:
        pid = uuid.UUID(item)
    except ValueError:
        return RedirectResponse("/estoque", status_code=303)
    from ..orm.custo_estoque_lab import pode_informar_custo_manual

    with env_of(ctx) as env:
        achado = [i for i in E.listar(env) if i["id"] == pid]
        permite_custo_manual = pode_informar_custo_manual(env)
    if not achado:
        toast(request, "error", "Item não encontrado ou inativo.")
        return RedirectResponse("/estoque", status_code=303)
    return render(request, "estoque_lancar.html", ctx, it=achado[0], tipo=tipo, motivos=E.MOTIVOS[tipo], motivos_ajuste=E.MOTIVOS_AJUSTE[tipo],
                  permite_custo_manual=permite_custo_manual)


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
            from ..orm.custo_estoque_lab import exigir_custo_manual
            from ..orm.operacoes import modo_lab

            if modo_lab(env.conn):
                custos = form.getlist("custo_unitario")
                if any(str(v).strip() for v in custos):
                    exigir_custo_manual(env)
                    if len(custos) != 1 or tipo != "entrada":
                        raise E.EstoqueErro("Informe o custo uma única vez, somente na entrada por compra.")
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
