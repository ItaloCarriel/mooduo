"""Configuração privada e receptor autenticado de notificações do Mercado Pago."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from .. import db
from ..addons.mooduo_ecommerce import mercadopago as M, servico as S

router = APIRouter()
BASE = "/site/ecommerce/config/mercado-pago"


def _admin(request):
    from .app import load_context

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return ctx


@router.get(BASE)
def definicoes(request: Request):
    from .app import env_of, render

    ctx = _admin(request)
    with env_of(ctx) as env:
        if not S.instalada(env):
            raise HTTPException(404)
        config = M.definicoes(env)
        diarios = [{"id":d.id,"nome":d.display_name} for d in M.diarios(env)]
    return render(request,"ecommerce_mercadopago.html",ctx,config=config,diarios=diarios,base=BASE)


@router.post(BASE)
def salvar(request: Request, ativo: bool = Form(False), pix: bool = Form(False), cartao: bool = Form(False),
           origem: str = Form(""), access_token: str = Form(""), webhook_secret: str = Form(""),
           diario_id: str = Form(""), baixar: bool = Form(False)):
    from .app import env_of, toast

    ctx = _admin(request)
    try:
        try:
            diario = uuid.UUID(diario_id) if diario_id else None
        except ValueError as exc:
            raise M.ErroMercadoPago("Diário inválido.") from exc
        with env_of(ctx) as env:
            if not S.instalada(env):
                raise HTTPException(404)
            M.configurar(env,ativo=ativo,pix=pix,cartao=cartao,origem=origem,acesso=access_token.strip(),
                        assinatura=webhook_secret.strip(),diario_id=diario,baixar=baixar)
        toast(request,"success","Mercado Pago configurado." if ativo else "Mercado Pago desativado para novos pedidos.")
    except M.ErroMercadoPago as exc:
        toast(request,"error",str(exc))
    return RedirectResponse(BASE,status_code=303)


@router.post("/api/ecommerce/mercado-pago/{cid:uuid}/{checkout:uuid}")
def webhook(request: Request, cid: uuid.UUID, checkout: uuid.UUID):
    if request.query_params.get("type") != "payment":
        raise HTTPException(400)
    ids = request.query_params.getlist("data.id")
    if len(ids) != 1:
        raise HTTPException(400)
    try:
        with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
            valido = M.avisar(env,checkout,request.headers.get("x-signature",""),
                             request.headers.get("x-request-id",""),ids[0])
    except M.ErroMercadoPago as exc:
        raise HTTPException(503) from exc
    if not valido:
        raise HTTPException(403)
    return Response(status_code=200)
