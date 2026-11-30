"""Página pública em que o cliente aprova ou recusa o orçamento da OS, pelo link que o atendente envia.

O link leva a empresa e um código aleatório: não exige login, e só mostra aquele orçamento.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import db
from ..addons.mooduo_service.servico import OsErro, responder_aprovacao
from ..addons.mooduo_settings.relatorio import _brl
from ..orm import Filter

router = APIRouter()


def _contexto(env, token: str):
    ap = env["svc.aprovacao"].search(Filter.eq("token", token), limit=1)
    if not ap:
        return None
    ordem = env["svc.ordem"].browse([ap.ordem_id])
    empresa = env["core.company"].browse([ordem.company_id])
    itens = [{"descricao": it.descricao or it.codigo or "—", "quantidade": f"{Decimal(str(it.quantidade)).normalize():f}",
              "preco": _brl(it.preco_unitario), "subtotal": _brl(it.subtotal)}
             for it in env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia, id", limit=200)]
    return {"ap": ap, "ordem": ordem, "empresa": empresa.nome_fantasia or empresa.razao_social, "itens": itens,
            "total": _brl(ordem.total)}


def _abrir(cid: uuid.UUID):
    return db.pooled_env(user_id=None, company_id=cid, company_ids=[cid])


@router.get("/aprovar/{cid}/{token}", response_class=HTMLResponse)
def aprovar_pagina(request: Request, cid: uuid.UUID, token: str):
    from .app import render

    with _abrir(cid) as env:
        dados = _contexto(env, token)
        if dados is None:
            return HTMLResponse("<h1>Link não encontrado</h1><p>Peça um novo link ao atendente.</p>", status_code=404)
        from datetime import date

        vencido = bool(dados["ap"].validade and date.today() > dados["ap"].validade)
        from ..views import ramo_do_env

        return render(request, "aprovacao_publica.html", None, **dados, vencido=vencido, cid=cid, token=token,
                      pet=ramo_do_env(env) == "petshop")


@router.post("/aprovar/{cid}/{token}")
def aprovar_responder(request: Request, cid: uuid.UUID, token: str, acao: str = Form(...), nome: str = Form(""),
                      obs: str = Form("")):
    from .app import toast

    try:
        with _abrir(cid) as env:
            responder_aprovacao(env, token, acao == "aprovar", nome, obs)
        toast(request, "success", "Resposta registrada. Obrigado!")
    except OsErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/aprovar/{cid}/{token}", status_code=303)
