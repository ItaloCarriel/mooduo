"""App Chat (chat interno da equipe, fase 1): canais à esquerda e a conversa à direita, como o Discuss do Odoo.

Rotas sob demanda do ``mooduo_mensagens`` (``ROTAS_SOB_DEMANDA`` em ``app.py``). Toda rota responde 404 quando o módulo
não está instalado ou o chat está desligado para a empresa (``mensagens.chat_canais``). Canal privado de que a pessoa
não é membro: 404, como se não existisse (a regra de registro do ``msg.canal`` já o esconde). A conversa atualiza ao
recarregar a página (sem websocket nesta fase)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import AccessError

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _ch():
    from ..addons.mooduo_mensagens import canais as CH

    return CH


def _exigir_chat(env) -> None:
    """404 sem o módulo ou com o chat desligado na empresa (o app não existe para ela)."""
    if not _ch().chat_ligado(env):
        raise HTTPException(404, "Chat não ligado")


def _canal_ou_404(env, canal_id):
    from ..addons.mooduo_mensagens import acesso as AC

    try:
        return AC.registro(env, _ch().MODELO, canal_id, "read")
    except AccessError:
        raise HTTPException(404, "Canal não encontrado") from None


def _erro(friendly_error, exc) -> str:
    from ..addons.mooduo_mensagens.acesso import MensagensErro

    if isinstance(exc, (MensagensErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def _uuid(txt):
    try:
        return uuid.UUID(str(txt)) if txt else None
    except (TypeError, ValueError):
        return None


def _acao(request: Request, volta: str, fn, ok, erro_volta: str | None = None):
    """POST padrão: confere o chat, roda ``fn(env)`` e volta com o aviso de sucesso ou do erro."""
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            res = fn(env)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(erro_volta or volta, status_code=303)
    texto = ok(res) if callable(ok) else ok
    if texto:
        toast(request, "success", texto)
    return RedirectResponse(volta(res) if callable(volta) else volta, status_code=303)


# ------------------------------------------------------------------ tela principal
def _pagina(request: Request, canal_id=None, q: str = "", pagina: int = 0):
    env_of, _fe, load_context, render, _toast = _web()
    CH = _ch()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        canais = CH.listar(env, q)
        atual, conversa, membros = None, None, []
        if canal_id is not None:
            rec = _canal_ou_404(env, canal_id)
            membros = CH.membros(env, rec.id)
            atual = {"id": rec.id, "nome": rec.nome, "descricao": rec.descricao or "", "privado": bool(rec.privado),
                     "membro": CH.eh_membro(env, rec), "pode_alterar": rec.criado_por == env.user_id or env.acesso.e_super()}
            conversa = CH.mensagens(env, rec.id, pagina=pagina)
        dados = dict(canais=[c for c in canais if c["membro"]], outros=[c for c in canais if not c["membro"]],
                     q=q, atual=atual, conversa=conversa, membros=membros, eu=env.user_id)
    return render(request, "chat.html", ctx, **dados)


@router.get("/chat", response_class=HTMLResponse)
def chat(request: Request, q: str = ""):
    return _pagina(request, None, q)


@router.get("/chat/novo", response_class=HTMLResponse)
def canal_novo(request: Request):
    return _form(request, None)


@router.get("/chat/{cid}", response_class=HTMLResponse)
def canal(request: Request, cid: uuid.UUID, q: str = "", pagina: int = 0):
    return _pagina(request, cid, q, pagina)


# ------------------------------------------------------------------ formulário do canal (novo e editar)
def _form(request: Request, cid):
    env_of, _fe, load_context, render, _toast = _web()
    CH = _ch()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        canal = {"id": None, "nome": "", "descricao": "", "privado": False}
        escolhidos = {env.user_id}
        if cid is not None:
            from ..addons.mooduo_mensagens import acesso as AC

            rec = _canal_ou_404(env, cid)
            try:
                AC.registro(env, CH.MODELO, rec.id, "write")
            except AccessError as exc:
                raise HTTPException(403, str(exc)) from None
            canal = {"id": rec.id, "nome": rec.nome, "descricao": rec.descricao or "", "privado": bool(rec.privado),
                     "criado_por": rec.criado_por}
            escolhidos = {m["usuario_id"] for m in CH.membros(env, rec.id)}
            if canal["criado_por"] not in escolhidos:
                canal["criado_por"] = None                    # quem criou saiu do canal: não volta pelo formulário
        dados = dict(canal=canal, usuarios=CH.usuarios_da_empresa(env), escolhidos=escolhidos, eu=env.user_id)
    return render(request, "chat_canal_form.html", ctx, **dados)


def _dados_form(form) -> dict:
    return {"nome": str(form.get("nome") or ""), "descricao": str(form.get("descricao") or ""),
            "privado": form.get("privado") in ("1", "on", "true"),
            "membros": [u for u in (_uuid(x) for x in form.getlist("membro")) if u]}


@router.post("/chat/novo")
async def canal_criar(request: Request):
    form = await request.form()
    d = _dados_form(form)
    CH = _ch()
    return _acao(request, lambda canal: f"/chat/{canal.id}",
                 lambda env: CH.criar_canal(env, d["nome"], descricao=d["descricao"], privado=d["privado"],
                                            membros=d["membros"]),
                 "Canal criado.", erro_volta="/chat/novo")


@router.get("/chat/{cid}/editar", response_class=HTMLResponse)
def canal_editar(request: Request, cid: uuid.UUID):
    return _form(request, cid)


@router.post("/chat/{cid}/editar")
async def canal_salvar(request: Request, cid: uuid.UUID):
    form = await request.form()
    d = _dados_form(form)
    CH = _ch()
    return _acao(request, f"/chat/{cid}",
                 lambda env: CH.salvar_canal(env, cid, nome=d["nome"], descricao=d["descricao"], privado=d["privado"],
                                             membros=d["membros"]),
                 "Canal salvo.", erro_volta=f"/chat/{cid}/editar")


# ------------------------------------------------------------------ entrar, sair e mensagens
@router.post("/chat/{cid}/entrar")
async def canal_entrar(request: Request, cid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.entrar(env, cid),
                 lambda novo: "Você entrou no canal." if novo else "Você já está no canal.")


@router.post("/chat/{cid}/sair")
async def canal_sair(request: Request, cid: uuid.UUID):
    CH = _ch()
    return _acao(request, "/chat", lambda env: CH.sair(env, cid),
                 lambda n: "Você saiu do canal." if n else "Você não era membro deste canal.", erro_volta=f"/chat/{cid}")


@router.post("/chat/{cid}/mensagens")
async def mensagem_postar(request: Request, cid: uuid.UUID):
    form = await request.form()
    corpo = str(form.get("corpo") or "")
    CH = _ch()
    return _acao(request, f"/chat/{cid}#fim", lambda env: CH.postar(env, cid, corpo), None, erro_volta=f"/chat/{cid}")


@router.post("/chat/{cid}/mensagens/{mid}/editar")
async def mensagem_editar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    form = await request.form()
    corpo = str(form.get("corpo") or "")
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.editar_mensagem(env, mid, corpo, canal_id=cid), "Mensagem editada.")


@router.post("/chat/{cid}/mensagens/{mid}/apagar")
async def mensagem_apagar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.apagar_mensagem(env, mid, canal_id=cid), "Mensagem apagada.")
