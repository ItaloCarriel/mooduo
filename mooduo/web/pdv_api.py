"""Leitura do cadastro de produto para o caixa (PDV).

Formato compacto (``mooduo_catalogo.models.pdv_record``): código de barras, nome,
unidade, preços, promoção, estoque, NCM, CFOP e tributação. Sempre na empresa
ativa da sessão, sem as demais empresas do usuário: o caixa vende por uma loja.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, HTTPException, Request

from .. import db
from ..orm import Filter
from .app import load_context

router = APIRouter()


def _pdv_env(ctx):
    if not ctx.get("company_id"):
        raise HTTPException(422, "Escolha uma empresa no topo da tela: o caixa vende por uma loja.")
    return db.pooled_env(user_id=ctx["user"]["id"], company_id=ctx["company_id"], company_ids=[ctx["company_id"]])


@router.get("/api/pdv/produtos")
def pdv_produtos(request: Request, q: str = "", alterados_desde: str = "", incluir_inativos: bool = False,
                 limit: int = 200, offset: int = 0):
    """Lista para carga do caixa. ``alterados_desde`` (ISO 8601) traz só o que mudou."""
    from ..addons.mooduo_catalogo.models import pdv_record

    ctx = load_context(request)
    conds = []
    if not incluir_inativos:
        conds.append(Filter.eq("inativo", False))
    if q.strip():
        t = q.strip()
        conds.append(Filter.or_(Filter.ilike("nome", t), Filter.eq("gtin", t), Filter.eq("sku", t.upper())))
    if alterados_desde:
        try:
            since = dt.datetime.fromisoformat(alterados_desde.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(422, "alterados_desde: use data e hora ISO, ex.: 2026-11-17T08:00:00-04:00") from None
        conds.append(Filter.ge("local_updated_at", since))
    dom = Filter.and_(*conds) if conds else Filter.TRUE
    with _pdv_env(ctx) as env:
        P = env["core.produto"]
        total = P.search_count(dom)
        recs = P.search(dom, order="nome", limit=max(1, min(limit, 1000)), offset=max(0, offset))
        return {"empresa_id": str(ctx["company_id"]), "total": total,
                "produtos": [pdv_record(env, r) for r in recs]}


@router.get("/api/pdv/produtos/{codigo}")
def pdv_produto(request: Request, codigo: str):
    """Um produto pelo código de barras (inclusive dos semelhantes), código ou código interno."""
    from ..addons.mooduo_catalogo.models import pdv_record

    ctx = load_context(request)
    c = codigo.strip()
    with _pdv_env(ctx) as env:
        P = env["core.produto"]
        conds = [Filter.eq("gtin", c), Filter.eq("sku", c.upper())]
        if c.isdigit() and len(c) <= 18:
            conds.append(Filter.eq("codigo_interno", int(c)))
            sem = env["catalogo.produto_semelhante"].search(Filter.eq("codigo_barras", c), limit=5)
            if sem:
                conds.append(Filter.in_("id", [s.produto_id for s in sem]))
        rec = P.search(Filter.or_(*conds), order="inativo, nome", limit=1)
        if not rec:
            raise HTTPException(404, "Produto não encontrado nesta loja.")
        return pdv_record(env, rec)


@router.get("/api/pdv/clientes")
def pdv_clientes(request: Request, q: str = "", limit: int = 50):
    """Pessoas da loja para o caixa: nome, documento, endereço, limite, classe e preço (sem segredos)."""
    from ..addons.mooduo_clientes.models import buscar_pessoas, pdv_pessoa

    ctx = load_context(request)
    with _pdv_env(ctx) as env:
        recs = buscar_pessoas(env, q, limit=max(1, min(limit, 200)))
        return {"empresa_id": str(ctx["company_id"]), "clientes": [pdv_pessoa(env, r) for r in recs]}


@router.get("/api/pdv/clientes/{codigo}")
def pdv_cliente(request: Request, codigo: str):
    """Uma pessoa pelo código gerado no cadastro."""
    from ..addons.mooduo_clientes.models import pdv_pessoa

    ctx = load_context(request)
    if not codigo.isdigit() or len(codigo) > 18:
        raise HTTPException(404, "Cliente não encontrado nesta loja.")
    with _pdv_env(ctx) as env:
        rec = env["core.parceiro"].search(Filter.eq("codigo", int(codigo)), limit=1)
        if not rec:
            raise HTTPException(404, "Cliente não encontrado nesta loja.")
        return pdv_pessoa(env, rec)
