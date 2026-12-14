"""Emissão autenticada e aceite público restrito a um convite."""
from __future__ import annotations

import uuid
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import db
from ..addons.mooduo_core import segmentos
from ..addons.mooduo_locacao import assinatura_contrato as AC
from ..addons.mooduo_locacao.servico import LocacaoErro
from ..orm import AccessError
from .app import env_of, load_context, render, toast

router = APIRouter()
PRIVADO = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow"}
PUBLICO = "/locacao/assinar-cliente"


def _resposta(response):
    response.headers.update(PRIVADO)
    return response


@router.get("/locacao/contratos/{rid:uuid}/assinatura-cliente", response_class=HTMLResponse)
def status(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            prova = AC.prova_atual(env, rid)
    except (AC.AssinaturaErro, AccessError):
        return _resposta(HTMLResponse("Contrato não encontrado.", status_code=404))
    return _resposta(render(request, "locacao_assinatura_interna.html", ctx, rid=rid, prova=prova))


@router.post("/locacao/contratos/{rid:uuid}/preparar-assinatura", response_class=HTMLResponse)
def preparar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            token, vence = AC.emitir(env, rid)
    except (AC.AssinaturaErro, AccessError, LocacaoErro) as exc:
        toast(request, "error", str(exc))
        return _resposta(RedirectResponse(f"/locacao/contratos/{rid}", status_code=303))
    link = f"{str(request.base_url).rstrip('/')}{PUBLICO}/{ctx['company_id']}#{token}"
    return _resposta(render(request, "locacao_assinatura_interna.html", ctx, rid=rid, link=link, vence=vence))


@router.get(PUBLICO + "/{cid:uuid}", response_class=HTMLResponse)
def pagina(request: Request, cid: uuid.UUID):
    # O fragmento nunca chega ao servidor; o navegador envia o token no corpo de uma requisição.
    response = render(request, "locacao_assinatura_publica.html", None, cid=cid, ciencia=AC.CIENCIA)
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return _resposta(response)


async def _campos(request: Request) -> dict:
    if request.headers.get("content-type", "").partition(";")[0].lower() != "application/x-www-form-urlencoded":
        return {}
    corpo = bytearray()
    async for bloco in request.stream():
        if len(corpo) + len(bloco) > 4096:
            return {}
        corpo.extend(bloco)
    try:
        valores = parse_qs(corpo.decode("ascii"), errors="strict", max_num_fields=5)
    except (UnicodeError, ValueError):
        return {}
    if any(len(v) != 1 for v in valores.values()):
        return {}
    return {chave: v[0] for chave, v in valores.items()}


def _operar(cid, dados, *, assinatura=False):
    try:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            if "mooduo_locacao" in segmentos.desligados(env.conn, cid):
                raise AC.LinkInvalido(AC.LINK_INVALIDO)
            token = dados.get("token", "")
            if assinatura:
                resultado = {"prova": AC.assinar(
                    env, token, nome=dados.get("nome", ""), cpf=dados.get("cpf", ""),
                    aceito=dados.get("aceito") == "on", texto_hash=dados.get("hash", ""),
                )}
            else:
                resultado = AC.abrir(env, token)
    except (AC.LinkInvalido, AccessError):
        return _resposta(JSONResponse({"erro": AC.LINK_INVALIDO}, status_code=404))
    except AC.AssinaturaErro as exc:
        return _resposta(JSONResponse({"erro": str(exc)}, status_code=400))
    except LocacaoErro:
        return _resposta(JSONResponse(
            {"erro": "Não foi possível confirmar esta locação. Solicite um novo link ao responsável."},
            status_code=409,
        ))
    return _resposta(JSONResponse(resultado))


@router.post(PUBLICO + "/{cid:uuid}/abrir")
async def abrir(request: Request, cid: uuid.UUID):
    return await run_in_threadpool(_operar, cid, await _campos(request))


@router.post(PUBLICO + "/{cid:uuid}/aceitar")
async def aceitar(request: Request, cid: uuid.UUID):
    return await run_in_threadpool(_operar, cid, await _campos(request), assinatura=True)
