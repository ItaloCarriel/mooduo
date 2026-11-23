"""Pet shop: telas próprias do aplicativo (pets, atendimentos de banho e tosa e avisos do dia).

Só existem com o módulo instalado. Elas mostram só o que é do pet shop: nada de veículo, equipamento ou oficina.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()
SITUACOES_ORDEM = ("Aberta", "Em atendimento", "Pronta", "Fechada")


def _web():
    from .app import env_of, load_context, render

    return env_of, load_context, render


def _ids_pet(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=20)]


def _ids_banho(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=20)]


@router.get("/petshop/pets", response_class=HTMLResponse)
def pets_pagina(request: Request):
    from ..orm import Filter

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        tipos = _ids_pet(env)
        pets = []
        if tipos:
            for p in env["svc.ativo"].search(Filter.and_(Filter.in_("tipo_id", tipos), Filter.eq("ativo", True)),
                                             order="nome", limit=1000):
                atr = p.atributos or {}
                pets.append({"id": p.id, "nome": p.nome, "cliente": p.cliente_id and env["core.parceiro"].browse([p.cliente_id]).nome or "",
                             "especie": atr.get("especie") or "", "peso": p.peso_kg})
    return render(request, "petshop_pets.html", ctx, pets=pets)


@router.get("/petshop/atendimentos", response_class=HTMLResponse)
def atendimentos_pagina(request: Request):
    from ..orm import Filter

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        tipos = _ids_banho(env)
        colunas: dict[str, list] = {}
        if tipos:
            for o in env["svc.ordem"].search(Filter.and_(Filter.in_("tipo_id", tipos)), order="data_entrada desc", limit=500):
                sit = (o.situacao_id and env["svc.situacao"].browse([o.situacao_id]).nome) or "Sem situação"
                colunas.setdefault(sit, []).append({"id": o.id, "nome": o.nome, "cliente": o.parceiro_id and env["core.parceiro"].browse([o.parceiro_id]).nome or "",
                                                    "observacoes": o.observacoes_pet or ""})
    return render(request, "petshop_atendimentos.html", ctx, colunas=colunas)


@router.get("/petshop/avisos", response_class=HTMLResponse)
def avisos_pagina(request: Request):
    from ..addons.mooduo_petshop import avisos as AV

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        lista = AV.avisos(env, 30)
    return render(request, "petshop_avisos.html", ctx, avisos=lista)
