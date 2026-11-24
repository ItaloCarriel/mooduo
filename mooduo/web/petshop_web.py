"""Pet shop: telas próprias do aplicativo (pets, atendimentos de banho e tosa e avisos do dia).

Só existem com o módulo instalado. Elas mostram só o que é do pet shop: nada de veículo, equipamento ou oficina.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter

router = APIRouter()
SITUACOES_ORDEM = ("Aberta", "Em atendimento", "Pronta", "Fechada")


def _web():
    from .app import env_of, load_context, render

    return env_of, load_context, render


def _sem_acento(txt) -> str:
    import unicodedata as _u
    return "".join(c for c in _u.normalize("NFD", str(txt or "")) if _u.category(c) != "Mn").lower()


def _casa(q: str, campos) -> bool:
    """Busca da lista: todas as palavras digitadas precisam aparecer em algum campo (sem acento, sem caixa)."""
    termos = _sem_acento(q).split()
    if not termos:
        return True
    texto = " ".join(_sem_acento(c) for c in campos)
    return all(term in texto for term in termos)


def _ids_pet(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=20)]


def _ids_banho(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=20)]


@router.get("/petshop/pets")
def pets_pagina():
    """Pets agora é a lista padrão de Ativos, filtrada pelo pet shop."""
    return RedirectResponse("/servicos/ativos?app=petshop", status_code=303)


@router.get("/petshop/pets/novo")
def pets_novo(request: Request):
    """Novo pet: abre o cadastro de ativo já com o tipo Pet."""
    env_of, load_context, _render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        tipos = _ids_pet(env)
    tipo = f"&tipo_id={tipos[0]}" if tipos else ""
    return RedirectResponse(f"/servicos/ativos/novo?app=petshop{tipo}", status_code=303)


@router.get("/petshop/atendimentos")
def atendimentos_pagina():
    """Banho e tosa e consultas agora são a lista padrão de ordens de serviço, filtrada pelo pet shop."""
    return RedirectResponse("/servicos?app=petshop", status_code=303)


@router.get("/petshop/avisos", response_class=HTMLResponse)
def avisos_pagina(request: Request, q: str = ""):
    from ..addons.mooduo_petshop import avisos as AV

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        lista = [a for a in AV.avisos(env, 30) if _casa(q, [a["titulo"], a["pet"], a["cliente"]])]
    return render(request, "petshop_avisos.html", ctx, avisos=lista, q=q)


def _folha(env, cid, d, codigo: str) -> dict:
    """O que a folha A4 mostra: a empresa, a data de emissão, o local e os dados de quem assinou."""
    from ..addons.mooduo_petshop import documentos as DC  # noqa: F401 — importa para registrar os modelos de documentos

    emp = env["core.company"].browse([cid])
    empresa = (emp.nome_fantasia or emp.razao_social or "") if emp else ""
    local = (getattr(emp, "municipio", "") or "") if emp else ""
    emitido = d.criado_em.strftime("%d/%m/%Y") if d.criado_em else ""
    return {"doc": {"nome": d.nome, "texto": d.texto or "", "estado": d.estado, "assinado_em": d.assinado_em,
                    "assinado_nome": d.assinado_nome or "", "assinado_cpf": d.assinado_cpf or "",
                    "prova": d.assinatura_hash or "", "hash": d.hash_texto or ""},
            "empresa": empresa, "local": local, "emitido": emitido, "cid": cid, "codigo": codigo, "erro": None}


# ---------------------------------------------------------------- termos e documentos (com assinatura)
def _publica_empresa(cid):
    from .. import db

    return db.pooled_env(user_id=None, company_id=cid, company_ids=[cid])


@router.get("/petshop/termos", response_class=HTMLResponse)
def termos_pagina(request: Request):
    env_of, load_context, render = _web()
    ctx = load_context(request)
    from ..addons.mooduo_petshop.termos_padrao import garantir_termos_padrao

    with env_of(ctx) as env:
        garantir_termos_padrao(env)                     # os modelos do sistema aparecem mesmo em instalações antigas
        termos = list(env["petshop.termo"].search(Filter.TRUE, order="nome", limit=300))
    return render(request, "petshop_termos.html", ctx, termos=termos)


@router.post("/petshop/termos")
async def termo_salvar(request: Request):
    from fastapi.responses import RedirectResponse

    from .app import toast

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            env["petshop.termo"].create({"nome": str(form.get("nome") or ""), "categoria": str(form.get("categoria") or "termo"),
                                         "texto": str(form.get("texto") or "")})
        toast(request, "success", "Termo salvo.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
    return RedirectResponse("/petshop/termos", status_code=303)


@router.get("/petshop/documentos", response_class=HTMLResponse)
def documentos_pagina(request: Request):
    env_of, load_context, render = _web()
    ctx = load_context(request)
    from ..addons.mooduo_petshop import documentos as DC

    with env_of(ctx) as env:
        docs = list(env["petshop.documento"].search(Filter.TRUE, order="criado_em desc", limit=300))
        linhas = [{"id": d.id, "nome": d.nome, "estado": d.estado, "criado": d.criado_em, "assinado": d.assinado_em,
                   "tutor": d.parceiro_id and env["core.parceiro"].browse([d.parceiro_id]).nome or "",
                   "link": f"/petshop/assinar/{ctx['company_id']}/{d.codigo}" if d.codigo else "",
                   "integro": DC.conferir(d), "prova": d.assinatura_hash or ""} for d in docs]
        termos = list(env["petshop.termo"].search(Filter.eq("ativo", True), order="nome", limit=300))
        tutores = list(env["core.parceiro"].search(Filter.TRUE, order="nome", limit=500))
        pets = list(env["svc.ativo"].search(Filter.eq("ativo", True), order="nome", limit=500))
    return render(request, "petshop_documentos.html", ctx, linhas=linhas, termos=termos, tutores=tutores, pets=pets)


@router.post("/petshop/documentos/emitir")
async def documento_emitir(request: Request):
    from fastapi.responses import RedirectResponse

    from .app import toast
    from ..addons.mooduo_petshop import documentos as DC

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            termo = env["petshop.termo"].browse([uuid.UUID(str(form.get("termo_id")))])
            tutor = env["core.parceiro"].browse([uuid.UUID(str(form.get("tutor_id")))]) if form.get("tutor_id") else None
            pet = env["svc.ativo"].browse([uuid.UUID(str(form.get("pet_id")))]) if form.get("pet_id") else None
            if not tutor:
                raise ValueError("Escolha o tutor.")
            DC.emitir(env, termo, tutor, pet)
        toast(request, "success", "Documento emitido. Envie o link ao tutor para assinar.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else "Não foi possível emitir o documento.")
    return RedirectResponse("/petshop/documentos", status_code=303)


@router.get("/petshop/assinar/{cid}/{codigo}", response_class=HTMLResponse)
def assinar_pagina(request: Request, cid: uuid.UUID, codigo: str):
    """Página pública para o tutor ler o termo e assinar. Sem login: o código é aleatório e vale por tempo limitado."""
    from .app import render

    with _publica_empresa(cid) as env:
        doc = env["petshop.documento"].search(Filter.eq("codigo", codigo), limit=1)
        if not doc:
            return HTMLResponse("Link inválido.", status_code=404)
        d = env["petshop.documento"].browse([doc.id])
        return render(request, "petshop_assinar.html", None, **_folha(env, cid, d, codigo))


@router.post("/petshop/assinar/{cid}/{codigo}", response_class=HTMLResponse)
async def assinar_enviar(request: Request, cid: uuid.UUID, codigo: str):
    from ..addons.mooduo_petshop import documentos as DC
    from .app import render

    form = await request.form()
    ip = request.client.host if request.client else ""
    agente = request.headers.get("user-agent", "")
    erro = None
    with _publica_empresa(cid) as env:
        doc = env["petshop.documento"].search(Filter.eq("codigo", codigo), limit=1)
        if not doc:
            return HTMLResponse("Link inválido.", status_code=404)
        try:
            d = DC.assinar_simples(env, doc, nome=str(form.get("nome") or ""), cpf=str(form.get("cpf") or ""), ip=ip,
                                   agente=agente, aceito=form.get("aceito") == "on")
        except ValueError as exc:
            erro = str(exc)
            d = env["petshop.documento"].browse([doc.id])
        return render(request, "petshop_assinar.html", None, **{**_folha(env, cid, d, codigo), "erro": erro})


# ---------------------------------------------------------------- avatar padrão do pet (sem foto)
_AVATARES = {
    "cao": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img" aria-label="Cachorro">
  <rect width="120" height="120" rx="18" fill="#e8f1ee"/>
  <path d="M34 46c-10 0-16 10-14 24 2 12 10 18 14 18l6-18z" fill="#8a5a36"/>
  <path d="M86 46c10 0 16 10 14 24-2 12-10 18-14 18l-6-18z" fill="#8a5a36"/>
  <ellipse cx="60" cy="62" rx="30" ry="28" fill="#c9965f"/>
  <ellipse cx="60" cy="74" rx="14" ry="11" fill="#f1dcc0"/>
  <circle cx="49" cy="58" r="3.6" fill="#1b1f24"/><circle cx="71" cy="58" r="3.6" fill="#1b1f24"/>
  <ellipse cx="60" cy="72" rx="4.5" ry="3.4" fill="#1b1f24"/>
  <path d="M55 80q5 4 10 0" stroke="#1b1f24" stroke-width="2" fill="none" stroke-linecap="round"/>
</svg>""",
    "gato": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img" aria-label="Gato">
  <rect width="120" height="120" rx="18" fill="#eef0f5"/>
  <path d="M30 30l6 22 14-12z" fill="#8c93a1"/>
  <path d="M90 30l-6 22-14-12z" fill="#8c93a1"/>
  <ellipse cx="60" cy="64" rx="30" ry="27" fill="#a9b0bd"/>
  <circle cx="49" cy="60" r="4" fill="#1b1f24"/><circle cx="71" cy="60" r="4" fill="#1b1f24"/>
  <path d="M56 72l4 3 4-3z" fill="#e0837a"/>
  <path d="M60 75v4M52 77q8 4 16 0M68 77q-8 4-16 0" stroke="#1b1f24" stroke-width="1.6" fill="none" stroke-linecap="round"/>
  <path d="M32 70h-14M32 76l-14 4M88 70h14M88 76l14 4" stroke="#1b1f24" stroke-width="1.4" stroke-linecap="round"/>
</svg>""",
}


@router.get("/petshop/avatar/{tipo}")
def avatar_pet(tipo: str):
    """Avatar padrão do pet quando não há foto: cachorro ou gato. Imagem fixa, sem dados do cliente."""
    from fastapi.responses import Response

    svg = _AVATARES.get(tipo)
    if not svg:
        return Response(status_code=404)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------- registrar consulta e banho e tosa na ficha do pet
def _botoes_pet(rec):
    """Botões da ficha do pet: abrem a consulta ou o banho e tosa já com o pet e o tutor."""
    if not rec or not rec.id:
        return []
    base = f"/petshop/pets/{rec.id}/registrar"
    return [{"url": base + "/consulta", "label": "Registrar consulta", "method": "post", "primary": True},
            {"url": base + "/banho", "label": "Registrar banho e tosa", "method": "post"}]


def _dominio_pets(request, env):
    """Lista de Ativos com ?app=petshop: só os pets."""
    ids = _ids_pet(env) or [uuid.UUID(int=0)]
    return Filter.in_("tipo_id", ids)


def _dominio_banho_consulta(request, env):
    """Lista de Ordens com ?app=petshop: só banho e tosa e consultas."""
    ids = _ids_banho(env) or [uuid.UUID(int=0)]
    return Filter.in_("tipo_id", ids)


def _ligar_listas() -> None:
    """A lista padrão mostra o pet shop com ?app=petshop: busca, filtros e ações do sistema."""
    from .records import CONFIG, LISTAS_POR_APP

    if "svc.ativo" in CONFIG:
        CONFIG["svc.ativo"]["prefill"] = tuple(CONFIG["svc.ativo"].get("prefill", ())) + ("tipo_id",)
    LISTAS_POR_APP["petshop"] = {
        "svc.ativo": {"cfg": {"title": "Pets", "one": "pet", "plural": "pets", "new_label": "Novo pet",
                              "create_choices": [("Novo pet", "/petshop/pets/novo")],
                              "empty_title": "Nenhum pet cadastrado ainda.",
                              "empty_text": "Cadastre o pet com o tutor para agendar consulta, banho e tosa."},
                      "dominio": _dominio_pets},
        "svc.ordem": {"cfg": {"title": "Banho e tosa e consultas",
                              "create_choices": [("Novo atendimento", "/servicos/novo?app=petshop")]},
                      "dominio": _dominio_banho_consulta},
    }


def _ligar_botoes() -> None:
    from .records import CONFIG

    if "svc.ativo" in CONFIG:
        CONFIG["svc.ativo"]["flow_buttons"] = _botoes_pet


_ligar_botoes()
_ligar_listas()


@router.post("/petshop/pets/{pid}/registrar/{tipo}")
async def registrar_atendimento(request: Request, pid: uuid.UUID, tipo: str):
    from fastapi.responses import RedirectResponse

    from ..addons.mooduo_petshop import atendimentos as AT

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        pet = env["svc.ativo"].browse([pid])
        if not pet:
            return RedirectResponse("/petshop/pets", status_code=303)
        ordem = AT.registrar(env, pet, tipo)
        oid = ordem.id
    return RedirectResponse(f"/servicos/{oid}?app=petshop", status_code=303)
