"""App Chat (chat interno da equipe, fase 1): canais à esquerda e a conversa à direita, como o Discuss do Odoo.

Rotas sob demanda do ``mooduo_mensagens`` (``ROTAS_SOB_DEMANDA`` em ``app.py``). Toda rota responde 404 quando o módulo
não está instalado ou o "Chat interno" está desligado em Módulos por empresa (a guarda ``guarda_modulos`` também barra
o prefixo ``/chat``). Canal privado de que a pessoa não é membro, mesmo o administrador: 404, como se não existisse (a
regra de registro do ``msg.canal`` já o esconde). A conversa atualiza ao recarregar a página (sem websocket nesta
fase)."""

from __future__ import annotations

import re
import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..orm import AccessError

router = APIRouter()



def _limite_leitura() -> int:
    """Lê no máximo isto de cada arquivo (o teto do armazenamento + 1: passou disso, o guardar recusa por tamanho)."""
    from ..addons.mooduo_mensagens import armazenamento as ARM

    return ARM.LIMITE_MAXIMO_MB * 1024 * 1024 + 1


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
def _pagina(request: Request, canal_id=None, q: str = "", pagina: int = 0, arquivados: int = 0):
    env_of, _fe, load_context, render, _toast = _web()
    CH = _ch()
    from ..addons.mooduo_mensagens import armazenamento as ARM

    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        atual, conversa, membros = None, None, []
        if canal_id is not None:
            rec = _canal_ou_404(env, canal_id)
            membros = CH.membros(env, rec.id)
            membro = CH.eh_membro(env, rec)
            atual = {"id": rec.id, "nome": rec.nome, "descricao": rec.descricao or "", "privado": bool(rec.privado),
                     "membro": membro, "pode_alterar": rec.criado_por == env.user_id or env.acesso.e_super()}
            conversa = CH.mensagens(env, rec.id, pagina=pagina)
            if membro and not pagina:
                # abriu o canal na última página: lido até a mensagem mais nova que a tela mostrou (não a do banco agora)
                CH.marcar_lido(env, rec, ate=conversa["mensagens"][-1]["quando"] if conversa["mensagens"] else None)
        canais = CH.listar(env, q)                        # depois de marcar: o canal aberto já sai sem não lidas
        dados = dict(canais=[c for c in canais if c["membro"]], outros=[c for c in canais if not c["membro"]],
                     arquivados=CH.arquivados(env) if arquivados else None,
                     q=q, atual=atual, conversa=conversa, membros=membros, eu=env.user_id,
                     limite_mb=ARM.limite_bytes(env) // (1024 * 1024), max_anexos=CH.MAX_ANEXOS)
    return render(request, "chat.html", ctx, **dados)


@router.get("/chat", response_class=HTMLResponse)
def chat(request: Request, q: str = "", arquivados: int = 0):
    return _pagina(request, None, q, arquivados=arquivados)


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


@router.post("/chat/{cid}/arquivar")
async def canal_arquivar(request: Request, cid: uuid.UUID):
    CH = _ch()
    return _acao(request, "/chat", lambda env: CH.arquivar(env, cid), "Canal arquivado.", erro_volta=f"/chat/{cid}")


@router.post("/chat/{cid}/desarquivar")
async def canal_desarquivar(request: Request, cid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.desarquivar(env, cid), "Canal reaberto.",
                 erro_volta="/chat?arquivados=1")


async def _arquivos(form) -> list[tuple[str, bytes]]:
    from ..addons.mooduo_mensagens.acesso import MensagensErro

    enviados = [f for f in form.getlist("arquivo") if hasattr(f, "read") and getattr(f, "filename", "")]
    if len(enviados) > _ch().MAX_ANEXOS:
        raise MensagensErro(f"Envie no máximo {_ch().MAX_ANEXOS} arquivos de uma vez.")
    limite = _limite_leitura()
    return [(f.filename, await f.read(limite)) for f in enviados]


@router.post("/chat/{cid}/mensagens")
async def mensagem_postar(request: Request, cid: uuid.UUID):
    form = await request.form()
    corpo = str(form.get("corpo") or "")
    CH = _ch()
    env_of, friendly_error, load_context, _render, toast = _web()
    try:
        with env_of(load_context(request)) as env:            # antes de ler os arquivos: chat ligado e membro do canal
            _exigir_chat(env)
            rec = _canal_ou_404(env, cid)
            if not CH.eh_membro(env, rec):
                from ..addons.mooduo_mensagens.acesso import MensagensErro

                raise MensagensErro("Entre no canal para escrever.")
        arquivos = await _arquivos(form)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(f"/chat/{cid}", status_code=303)
    return _acao(request, f"/chat/{cid}#fim", lambda env: CH.postar(env, cid, corpo, anexos=arquivos), None,
                 erro_volta=f"/chat/{cid}")


_INTERVALO = re.compile(r"bytes=(\d*)-(\d*)$")


@router.get("/chat/{cid}/anexos/{aid}")
def anexo(request: Request, cid: uuid.UUID, aid: uuid.UUID, baixar: int = 0):
    """O arquivo de uma mensagem do canal (só quem vê o canal; mensagem apagada: 404). Imagem, vídeo e áudio abrem
    na tela; o resto baixa. Atende ``Range`` (o Safari só toca vídeo e áudio assim)."""
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        _canal_ou_404(env, cid)
        achado = _ch().anexo_do_canal(env, cid, aid)
    if not achado:
        return Response(status_code=404)
    dados, mime, nome = achado
    # PDF baixa: com o sandbox do CSP o leitor de PDF do navegador não abre na tela
    inline = mime.startswith(("image/", "video/", "audio/"))
    disp = "attachment" if baixar or not inline else "inline"
    seguro = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    # o cabeçalho vai em latin-1: o filename= leva só ASCII; o nome de verdade (acentos, emoji) vai no filename*
    ascii_ = "".join(ch if 32 <= ord(ch) < 127 else "_" for ch in seguro) or "anexo"
    # no-cache: apagada a mensagem, o navegador confere de novo (não serve a cópia guardada)
    cab = {"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes",
           "Content-Security-Policy": "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox",
           "Content-Disposition": f"{disp}; filename=\"{ascii_}\"; filename*=UTF-8''{quote(seguro)}"}
    total = len(dados)
    m = _INTERVALO.match((request.headers.get("range") or "").strip())
    if m and total and (m.group(1) or m.group(2)):
        if m.group(1):
            ini = int(m.group(1))
            fim = min(int(m.group(2)) if m.group(2) else total - 1, total - 1)
        else:                                              # "bytes=-500": os últimos 500
            ini, fim = max(0, total - int(m.group(2))), total - 1
        if ini > fim or ini >= total:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
        cab["Content-Range"] = f"bytes {ini}-{fim}/{total}"
        return Response(dados[ini:fim + 1], status_code=206, media_type=mime, headers=cab)
    return Response(dados, media_type=mime, headers=cab)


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
