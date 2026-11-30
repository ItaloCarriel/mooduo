"""Seleção das combinações do modelo para gerar produtos."""

import json
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter
from .app import env_of, friendly_error, load_context, render, toast

BASE = "/catalogo/modelos-moda"
router = APIRouter()


def _modelo(env, rid):
    modelo = env["catalogo.modelo_moda"].browse(rid)
    if not modelo or modelo.company_id != env.company_id:
        raise HTTPException(404, "Modelo indisponível na empresa ativa.")
    return modelo


def _grade(request, ctx, rid, form=None, error=None):
    from ..addons.mooduo_catalogo.grade_moda import sugerir_sku

    with env_of(ctx) as env:
        modelo = _modelo(env, rid)
        produtos = env["core.produto"].search(Filter.eq("modelo_moda_id", rid))
        existentes = {(p.cor, p.tamanho_moda): p for p in produtos}
        marcadas = set(form.getlist("combinacao")) if form is not None else set()
        linhas = []
        for cor, tamanho in modelo.combinacoes():
            chave = json.dumps([cor, tamanho], ensure_ascii=False)
            padrao = sugerir_sku(modelo.referencia, cor, tamanho)
            linhas.append({"cor": cor, "tamanho": tamanho, "chave": chave, "marcada": chave in marcadas,
                           "sku": form.get("sku." + chave, padrao) if form is not None else padrao,
                           "produto": existentes.get((cor, tamanho))})
        return render(request, "grade_moda.html", ctx, modelo=modelo, linhas=linhas, error=error, base=BASE)


@router.get(BASE + "/{rid:uuid}/grade", response_class=HTMLResponse)
def ver_grade(request: Request, rid: uuid.UUID):
    return _grade(request, load_context(request), rid)


@router.post(BASE + "/{rid:uuid}/grade", response_class=HTMLResponse)
async def gerar_grade(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            modelo = _modelo(env, rid)
            selecao = []
            for chave in form.getlist("combinacao"):
                try:
                    par = json.loads(chave)
                except (TypeError, ValueError):
                    par = None
                if not isinstance(par, list) or len(par) != 2 or not all(isinstance(v, str) for v in par):
                    raise ValueError("Combinação inválida. Confira a seleção.")
                selecao.append((*par, form.get("sku." + chave, "")))
            criadas = modelo.gerar(selecao)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — volta à seleção, com a transação já desfeita
        return _grade(request, ctx, rid, form=form, error=friendly_error(exc))
    toast(request, "success", f"Variações criadas: {len(criadas)}.")
    return RedirectResponse(f"{BASE}/{rid}/grade", status_code=303)
