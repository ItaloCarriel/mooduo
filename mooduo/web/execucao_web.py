"""Execução da OS na web: apontar horas, fotos, documentos e a assinatura do cliente."""

from __future__ import annotations

import base64
import binascii
import html
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_service import execucao as EX
from ..addons.mooduo_service.servico import OsErro
from ..orm import Filter

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _conferir_acesso(env, ordem_id) -> None:
    """O técnico só mexe nas OS dele; atendente e gerente, em todas."""
    from ..addons.mooduo_service.acesso import tecnico_pode
    from .servico_web import papel_do_env

    papel, tecnico_id = papel_do_env(env)
    if papel == "tecnico" and not tecnico_pode(env, tecnico_id, ordem_id):
        raise OsErro("Esta OS não é sua.")


def _erro(friendly_error, exc) -> str:
    return str(exc) if isinstance(exc, OsErro) else friendly_error(exc)


def _acao(request: Request, rid: uuid.UUID, fn, ok: str, volta: str | None = None):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    volta = volta or f"/servicos/{rid}"
    try:
        with env_of(ctx) as env:
            ordem = env["svc.ordem"].browse([rid])
            if not ordem:
                raise OsErro("OS não encontrada nesta empresa.")
            _conferir_acesso(env, rid)
            fn(env, ordem)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


@router.post("/servicos/{rid}/apontamento/iniciar")
def apontamento_iniciar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, EX.iniciar_apontamento, "Tempo em andamento. Pare quando terminar.")


@router.post("/servicos/{rid}/apontamento/parar")
def apontamento_parar(request: Request, rid: uuid.UUID):
    return _acao(request, rid, EX.parar_apontamento, "Apontamento fechado.")


@router.get("/servicos/{rid}/anexos", response_class=HTMLResponse)
def anexos_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        ordem = env["svc.ordem"].browse([rid])
        if not ordem:
            toast(request, "error", "OS não encontrada nesta empresa.")
            return RedirectResponse("/servicos", status_code=303)
        try:
            _conferir_acesso(env, rid)
        except OsErro as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/servicos", status_code=303)
        itens = [{"id": a.id, "tipo": a.tipo, "legenda": a.legenda or a.nome or "", "mime": a.mime or "",
                  "quem": a.usuario or "", "quando": a.criado_em}
                 for a in env["svc.anexo"].search(Filter.eq("ordem_id", rid), order="criado_em, id", limit=300)]
        info = {"id": ordem.id, "nome": ordem.nome, "estado": ordem.estado, "cliente": ordem.cliente_nome or ""}
        from ..views import ramo_do_env
        pet = ramo_do_env(env) == "petshop"
    return render(request, "servicos_anexos.html", ctx, os=info, anexos=itens, pode_editar=info["estado"] != "cancelada",
                  pet=pet)


@router.post("/servicos/{rid}/anexos")
async def anexos_enviar(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    tipo = (form.get("tipo") or "foto").strip()
    legenda = (form.get("legenda") or "").strip()
    arquivos = [f for f in form.getlist("arquivo") if hasattr(f, "read")]
    volta = f"/servicos/{rid}/anexos"
    try:
        if not arquivos or not any(getattr(f, "filename", "") for f in arquivos):
            raise OsErro("Escolha ao menos um arquivo.")
        with env_of(ctx) as env:
            ordem = env["svc.ordem"].browse([rid])
            if not ordem:
                raise OsErro("OS não encontrada nesta empresa.")
            _conferir_acesso(env, rid)
            for f in arquivos:
                if not getattr(f, "filename", ""):
                    continue
                EX.adicionar_anexo(env, ordem, await f.read(), nome=f.filename, tipo=tipo, legenda=legenda)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Arquivo enviado.")
    return RedirectResponse(volta, status_code=303)


@router.post("/servicos/{rid}/assinatura")
async def assinatura(request: Request, rid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    volta = f"/servicos/{rid}/anexos"
    try:
        bruto = (form.get("imagem") or "")
        cabeca, _, corpo = bruto.partition(",")
        try:
            png = base64.b64decode(corpo, validate=True) if cabeca.startswith("data:image/png") else b""
        except (binascii.Error, ValueError):
            png = b""
        with env_of(ctx) as env:
            ordem = env["svc.ordem"].browse([rid])
            if not ordem:
                raise OsErro("OS não encontrada nesta empresa.")
            _conferir_acesso(env, rid)
            EX.registrar_assinatura(env, ordem, png, form.get("nome") or "")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Assinatura registrada.")
    return RedirectResponse(volta, status_code=303)


@router.get("/servicos/anexos/{aid}/arquivo")
def anexo_arquivo(request: Request, aid: uuid.UUID):
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:                              # RLS: só a empresa que o usuário enxerga
        a = env["svc.anexo"].browse([aid])
        try:
            if a:
                _conferir_acesso(env, a.ordem_id)
        except OsErro:
            return Response(status_code=404)
        row = a._records[0] if a else None
        dados = bytes(row.get("arquivo") or b"") if row else b""
        mime = (row or {}).get("mime") or "application/octet-stream"
        nome = (row or {}).get("nome") or "anexo"
    if not dados:
        return Response(status_code=404)
    return Response(dados, media_type=mime, headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="{html.escape(nome, quote=True)}"'})


@router.post("/servicos/anexos/{aid}/excluir")
def anexo_excluir(request: Request, aid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    volta = "/servicos"
    try:
        with env_of(ctx) as env:
            a = env["svc.anexo"].browse([aid])
            if not a:
                raise OsErro("Anexo não encontrado.")
            volta = f"/servicos/{a.ordem_id}/anexos"
            _conferir_acesso(env, a.ordem_id)
            EX.remover_anexo(env, a)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Anexo removido.")
    return RedirectResponse(volta, status_code=303)
