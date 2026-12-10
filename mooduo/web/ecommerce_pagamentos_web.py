"""Notificação de checkout da loja. A confirmação acontece no agendador."""

import json
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import db
from ..addons.mooduo_ecommerce import online

router = APIRouter()


@router.post("/api/ecommerce/infinitepay/{cid:uuid}/{ref:uuid}/{assinatura}")
async def aviso_checkout(request: Request,cid: uuid.UUID,ref: uuid.UUID,assinatura: str):
    parte = bytearray()
    async for pedaco in request.stream():
        if len(parte)+len(pedaco)>32768:
            raise HTTPException(413)
        parte.extend(pedaco)
    try:
        dados = json.loads(parte)
    except (ValueError,UnicodeError) as exc:
        raise HTTPException(400) from exc
    with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
        if not online.avisar(env,ref,assinatura,dados):
            raise HTTPException(404)
    return Response(status_code=200)
