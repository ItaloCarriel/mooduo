"""Favoritos da busca das listas (salvar, listar e excluir)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..orm import registry
from . import busca_avancada as B
from .app import env_of, load_context

router = APIRouter()


def _chave(env, model: str) -> str:
    if model != B.PONTO_REGISTROS:
        return model
    from ..addons.mooduo_core import segmentos
    from .app import _exigir_modulo

    _exigir_modulo("mooduo_ponto")()
    if not env.company_id or "mooduo_ponto" in segmentos.desligados(env.conn, env.company_id):
        raise HTTPException(404, "Módulo não instalado na empresa.")
    return B.chave_favorito_ponto(env.company_id)


@router.get("/busca/favoritos")
def listar(request: Request, model: str = ""):
    ctx = load_context(request)
    if model != B.PONTO_REGISTROS and model not in registry:
        return JSONResponse({"itens": []})
    with env_of(ctx) as env:
        chave = _chave(env, model)
        return JSONResponse({"itens": B.listar_favoritos(env, ctx["user"]["id"], chave)})


@router.post("/busca/favoritos")
async def salvar(request: Request):
    ctx = load_context(request)
    corpo = await request.json()
    model = str(corpo.get("model") or "")
    if model != B.PONTO_REGISTROS and model not in registry:
        return JSONResponse({"ok": False, "mensagem": "Lista desconhecida."}, status_code=422)
    try:
        with env_of(ctx) as env:
            chave = _chave(env, model)
            consulta = str(corpo.get("consulta") or "")
            if model == B.PONTO_REGISTROS:
                from .. import clock
                from .ponto_web import _parametros

                if len(consulta) > 4000:
                    raise ValueError("Busca muito longa.")
                consulta = B.consulta_limpa(consulta, B.PONTO_FAVORITO_PARAMS)
                try:
                    _parametros(Request({"type": "http", "query_string": consulta.encode()}), clock.hoje(env))
                except HTTPException as exc:
                    raise ValueError(str(exc.detail)) from exc
            rid = B.salvar_favorito(env, ctx["user"]["id"], chave, str(corpo.get("nome") or ""), consulta,
                                    bool(corpo.get("padrao")), bool(corpo.get("compartilhada")))
    except ValueError as exc:
        return JSONResponse({"ok": False, "mensagem": str(exc)}, status_code=422)
    return JSONResponse({"ok": True, "id": rid})


@router.post("/busca/favoritos/{fid}/excluir")
def excluir(request: Request, fid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        feito = B.excluir_favorito(env, ctx["user"]["id"], fid)
    return JSONResponse({"ok": feito}, status_code=200 if feito else 404)
