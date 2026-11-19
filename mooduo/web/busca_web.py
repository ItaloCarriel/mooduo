"""Favoritos da busca das listas (salvar, listar e excluir)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..orm import registry
from . import busca_avancada as B
from .app import env_of, load_context

router = APIRouter()


@router.get("/busca/favoritos")
def listar(request: Request, model: str = ""):
    ctx = load_context(request)
    if model not in registry:
        return JSONResponse({"itens": []})
    with env_of(ctx) as env:
        return JSONResponse({"itens": B.listar_favoritos(env, ctx["user"]["id"], model)})


@router.post("/busca/favoritos")
async def salvar(request: Request):
    ctx = load_context(request)
    corpo = await request.json()
    model = str(corpo.get("model") or "")
    if model not in registry:
        return JSONResponse({"ok": False, "mensagem": "Lista desconhecida."}, status_code=422)
    try:
        with env_of(ctx) as env:
            rid = B.salvar_favorito(env, ctx["user"]["id"], model, str(corpo.get("nome") or ""), str(corpo.get("consulta") or ""),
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
