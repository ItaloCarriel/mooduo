"""App Chat (chat interno da equipe): lista de conversas à esquerda e a conversa em balões à direita, no padrão de
um mensageiro (WhatsApp); no celular, lista e conversa em telas separadas, com voltar.

Rotas sob demanda do ``mooduo_mensagens`` (``ROTAS_SOB_DEMANDA`` em ``app.py``). Toda rota responde 404 quando o módulo
não está instalado ou não há empresa ativa. Antigas opções por ramo não desligam o Chat nativo. Canal privado (e mensagem direta) de que a pessoa não é membro, mesmo o administrador: 404, como
se não existisse (a regra de registro do ``msg.canal`` já o esconde). A conversa atualiza ao recarregar a página; a
presença ("online") é atualizada por um aviso periódico da própria tela (sem websocket nesta fase)."""

from __future__ import annotations

import re
import uuid
import hmac
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ..orm import AccessError

router = APIRouter()

# emojis de texto para o campo de envio (o botão Emoji); as reações usam a lista fechada de canais.EMOJIS
EMOJIS_TEXTO = ("😀", "😂", "😊", "😍", "🤔", "😮", "😢", "😡", "👍", "👏", "🙏", "🎉", "❤️", "✅", "❌", "⚠️", "📎", "📅",
                "📞", "🚚", "🔧", "💰")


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
    """404 quando o módulo nativo ou a empresa ativa não está disponível."""
    if not _ch().chat_ligado(env):
        raise HTTPException(404, "Chat indisponível")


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


def _acao(request: Request, volta, fn, ok, erro_volta: str | None = None, canal=None):
    """POST padrão: confere o chat, roda ``fn(env)`` e volta com o aviso de sucesso ou do erro.

    ``volta`` e ``ok`` aceitam um valor fixo ou uma função do resultado de ``fn``."""
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            if canal is not None:
                _canal_ou_404(env, canal)                   # não-membro de privado: 404, como a tela
            res = fn(env)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(erro_volta or (volta if isinstance(volta, str) else "/chat"), status_code=303)
    texto = ok(res) if callable(ok) else ok
    if texto:
        toast(request, "success", texto)
    return RedirectResponse(volta(res) if callable(volta) else volta, status_code=303)


# ------------------------------------------------------------------ tela principal
def _pagina(request: Request, canal_id=None, q: str = "", pagina: int = 0, arquivados: int = 0, *, modo: str = "",
            busca: str = "", responder: str = "", evo_id=None):
    """``modo``: "" (a conversa), "fixadas", "anexos", "buscar" (dentro do canal) ou "favoritas" (sem canal)."""
    env_of, _fe, load_context, render, _toast = _web()
    CH = _ch()
    from ..addons.mooduo_mensagens import armazenamento as ARM

    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        CH.marcar_presenca(env)
        atual, conversa, membros, lista, responde, leituras, visto_ate = None, None, [], None, None, {}, None
        if canal_id is not None:
            rec = _canal_ou_404(env, canal_id)
            membros = CH.membros(env, rec.id)
            situacao = CH.situacao(env, rec.id)
            membro = bool(situacao.get("membro"))
            direto = rec.tipo == "direto"
            outro = None
            if direto:
                outro = next((m for m in membros if m["usuario_id"] != env.user_id), None)
            atual = {"id": rec.id, "nome": (outro["nome"] if outro else rec.nome) or "", "descricao": rec.descricao or "",
                     "privado": bool(rec.privado), "membro": membro, "direto": direto, "outro": outro,
                     "online": bool(outro) and CH.online(env, [outro["usuario_id"]]) != set(),
                     "silenciado": bool(situacao.get("silenciado")),
                     "pode_alterar": (not direto) and (rec.criado_por == env.user_id or env.acesso.e_super())}
            leituras = CH.leituras(env, rec.id)          # visto de lida (✓✓) nas mensagens próprias
            outros_ids = [m["usuario_id"] for m in membros if m["usuario_id"] != env.user_id]
            # ✓✓ quando todos os outros membros já leram até ali (na direta, a outra pessoa)
            visto_ate = min((leituras[i] for i in outros_ids), default=None) \
                if outros_ids and all(i in leituras for i in outros_ids) else None
            if modo == "fixadas":
                lista = CH.fixadas(env, rec.id)
            elif modo == "anexos":
                lista = CH.anexos_do_canal(env, rec.id)
            elif modo == "buscar":
                lista = CH.buscar(env, rec.id, busca)
            else:
                conversa = CH.mensagens(env, rec.id, pagina=pagina)
                if membro and not pagina:
                    # abriu o canal na última página: lido até a mensagem mais nova que a tela mostrou (não a do banco agora)
                    CH.marcar_lido(env, rec, ate=conversa["mensagens"][-1]["quando"] if conversa["mensagens"] else None)
                if membro and _uuid(responder):
                    responde = CH.mensagem_para_responder(env, rec.id, responder)
        elif modo == "favoritas":
            lista = CH.favoritas(env)
        canais = CH.listar(env, q)                        # depois de marcar: o canal aberto já sai sem não lidas
        usuarios = CH.usuarios_da_empresa(env)
        ja_no_canal = {m["usuario_id"] for m in membros}
        from datetime import timedelta

        from .. import clock

        hoje = clock.hoje(env)
        meus = [c for c in canais if c["membro"]]
        # como num mensageiro: conversa com mensagem mais nova primeiro (canal público p/ descobrir segue por nome)
        meus.sort(key=lambda c: (c["ultima"] is not None, c["ultima"].timestamp() if c["ultima"] else 0), reverse=True)
        portal = CH.eh_portal(env)
        equipe = []
        if portal:                                         # quem o cliente pode chamar: a equipe interna, com online
            vistos = CH.online(env, [u["id"] for u in usuarios if not u["portal"]])
            equipe = [{**u, "online": u["id"] in vistos} for u in usuarios
                      if not u["portal"] and u["id"] != env.user_id]
        from ..addons.mooduo_whatsapp import chat_ponte as WA

        from ..addons.mooduo_whatsapp import evolution_chat as EVO

        evo = evo_ficha = None
        try:
            from . import evolution_inbox as INBOX

            evo, evo_ficha = INBOX.carregar(env, request, q, evo_id)
        except EVO.ChatErro:
            if modo == "evolution":
                raise HTTPException(404, "Chat Evolution indisponível") from None
        dados = dict(evo=evo, evo_ficha=evo_ficha, evo_chave=uuid.uuid4(),
                     whatsapp=WA.recentes(env, ctx, q), canais=meus, outros=[c for c in canais if not c["membro"]],
                     diretos=CH.diretos(env), leituras=leituras, visto_ate=visto_ate, portal=portal, equipe=equipe,
                     chat_fuso=clock.fuso(env).key, hoje=hoje.strftime("%d/%m/%Y"), ontem=(hoje - timedelta(days=1)).strftime("%d/%m/%Y"),
                     arquivados=CH.arquivados(env) if arquivados and not portal else None,
                     q=q, atual=atual, conversa=conversa, lista=lista, modo=modo, busca=busca, responde=responde,
                     membros=membros, eu=env.user_id, limite_mb=ARM.limite_bytes(env) // (1024 * 1024),
                     max_anexos=CH.MAX_ANEXOS, emojis=CH.EMOJIS, emojis_texto=EMOJIS_TEXTO,
                     pessoas_dm=[u for u in usuarios if u["id"] != env.user_id and not (portal and u["portal"])],
                     pessoas_convite=[u for u in usuarios if u["id"] not in ja_no_canal and not u["portal"]])
    response = render(request, "chat.html", ctx, **dados)
    if evo is not None:
        response.headers["Cache-Control"] = "private, no-store"
    return response


@router.get("/chat", response_class=HTMLResponse)
def chat(request: Request, q: str = "", arquivados: int = 0, favoritas: int = 0):
    return _pagina(request, None, q, arquivados=arquivados, modo="favoritas" if favoritas else "")


@router.get("/chat/novo", response_class=HTMLResponse)
def canal_novo(request: Request):
    return _form(request, None)


@router.get("/chat/presenca")
def presenca(request: Request):
    """Aviso periódico da tela: marca a pessoa como presente e devolve quem está online na empresa."""
    env_of, _fe, load_context, _render, _toast = _web()
    CH = _ch()
    with env_of(load_context(request)) as env:
        _exigir_chat(env)
        CH.marcar_presenca(env)
        vistos = CH.online(env, [u["id"] for u in CH.usuarios_da_empresa(env)])
    return JSONResponse({"online": sorted(str(u) for u in vistos)})


@router.get("/chat/recentes")
def recentes(request: Request, tipo: str = "tudo", q: str = ""):
    """Resultados privados e sem cache; abrir a barra não altera a conversa."""
    env_of, _fe, load_context, _render, _toast = _web()
    if tipo not in {"tudo", "direto", "canal"}:
        raise HTTPException(422)
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        try:
            conversas = _ch().recentes(env, tipo, q)
            if tipo != "canal":
                from ..addons.mooduo_whatsapp import chat_ponte as WA

                conversas = sorted(conversas + WA.recentes(env, ctx, q),
                                   key=lambda item: item["quando"], reverse=True)[:40]
        except AccessError as exc:
            raise HTTPException(403) from exc
    return JSONResponse({"conversas": conversas}, headers={"Cache-Control": "private, no-store"})


# ------------------------------------------------------------------ janelas flutuantes (balões do menu do topo)
# Abrir uma conversa pelo menu de mensagens abre uma janela pequena no canto da tela, como no Odoo, em vez do app.
# Tudo em JSON e sem cache; as mesmas regras da tela: chat ligado, privado só para membro, escrever só membro.
JANELA_QTD = 30
_SEM_CACHE = {"Cache-Control": "private, no-store"}


def _json_erro(friendly_error, exc, status: int = 400) -> JSONResponse:
    return JSONResponse({"erro": _erro(friendly_error, exc)}, status_code=status, headers=_SEM_CACHE)


def _mensagem_json(cid, m: dict) -> dict:
    resposta = m.get("responde_a")
    return {"id": str(m["id"]), "autor": m["autor"], "meu": bool(m["meu"]), "corpo": m["corpo"],
            "apagada": bool(m["apagada"]), "quando": m["quando"].isoformat() if m["quando"] else "",
            "editada": bool(m["editada_em"]),
            "responde_a": {"autor": resposta["autor"], "corpo": resposta["corpo"]} if resposta else None,
            "anexos": [{"nome": a["nome"], "tipo": a["tipo"], "url": f"/chat/{cid}/anexos/{a['id']}"} for a in m["anexos"]]}


@router.get("/chat/pessoas")
def pessoas(request: Request, q: str = ""):
    """Quem pode receber mensagem direta (a janela "Nova mensagem"), com online; a própria pessoa fica de fora."""
    env_of, _fe, load_context, _render, _toast = _web()
    CH = _ch()
    q = " ".join(q.split())[:80].casefold()
    with env_of(load_context(request)) as env:
        _exigir_chat(env)
        portal = CH.eh_portal(env)
        lista = [u for u in CH.usuarios_da_empresa(env) if u["id"] != env.user_id and not (portal and u["portal"])
                 and (not q or q in (u["nome"] or "").casefold() or q in (u["login"] or "").casefold())][:20]
        vistos = CH.online(env, [u["id"] for u in lista])
    return JSONResponse({"pessoas": [{"id": str(u["id"]), "nome": u["nome"], "online": u["id"] in vistos}
                                     for u in lista]}, headers=_SEM_CACHE)


@router.post("/chat/direto/janela")
async def direto_janela(request: Request):
    """Como ``/chat/direto``, mas devolve o id da conversa em JSON para abrir a janela flutuante."""
    form = await request.form()
    env_of, friendly_error, load_context, _render, _toast = _web()
    try:
        with env_of(load_context(request)) as env:
            _exigir_chat(env)
            cid = _ch().abrir_direto(env, str(form.get("usuario") or ""))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return _json_erro(friendly_error, exc)
    return JSONResponse({"id": str(cid)}, headers=_SEM_CACHE)


@router.get("/chat/{cid}/janela")
def janela(request: Request, cid: uuid.UUID):
    """A conversa para a janela flutuante: cabeçalho e as últimas mensagens. Membro: marca como lida até a última."""
    from ..addons.mooduo_mensagens import armazenamento as ARM

    env_of, _fe, load_context, _render, _toast = _web()
    CH = _ch()
    with env_of(load_context(request)) as env:
        _exigir_chat(env)
        rec = _canal_ou_404(env, cid)
        membro = CH.eh_membro(env, rec)
        direto = rec.tipo == "direto"
        outro = next((m for m in CH.membros(env, rec.id) if m["usuario_id"] != env.user_id), None) if direto else None
        conversa = CH.mensagens(env, rec.id, por_pagina=JANELA_QTD)
        if membro and conversa["mensagens"]:
            CH.marcar_lido(env, rec, ate=conversa["mensagens"][-1]["quando"])
        dados = {"id": str(rec.id), "nome": (outro["nome"] if outro else rec.nome) or "Conversa", "direto": direto,
                 "membro": membro, "online": bool(outro) and bool(CH.online(env, [outro["usuario_id"]])),
                 "mensagens": [_mensagem_json(rec.id, m) for m in conversa["mensagens"]],
                 "emojis": list(EMOJIS_TEXTO), "max_anexos": CH.MAX_ANEXOS,
                 "limite_mb": ARM.limite_bytes(env) // (1024 * 1024)}
    return JSONResponse(dados, headers=_SEM_CACHE)


@router.post("/chat/{cid}/janela/mensagens")
async def janela_postar(request: Request, cid: uuid.UUID):
    """Envia pela janela flutuante: texto e/ou arquivos (``arquivo``: foto, vídeo, áudio gravado ou documento), com os
    mesmos limites da tela do Chat. As respostas citando outra mensagem seguem pela tela do Chat."""
    from ..addons.mooduo_mensagens.acesso import MensagensErro

    form = await request.form()
    env_of, friendly_error, load_context, _render, _toast = _web()
    CH = _ch()
    try:
        with env_of(load_context(request)) as env:            # antes de ler os arquivos: chat ligado e membro
            _exigir_chat(env)
            if not CH.eh_membro(env, _canal_ou_404(env, cid)):
                raise MensagensErro("Entre no canal para escrever.")
        arquivos = await _arquivos(form)
        with env_of(load_context(request)) as env:
            _exigir_chat(env)
            rec = _canal_ou_404(env, cid)
            m = CH.postar(env, rec.id, str(form.get("corpo") or ""), anexos=arquivos)
            CH.marcar_lido(env, rec)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return _json_erro(friendly_error, exc)
    return JSONResponse({"id": str(m.id)}, headers=_SEM_CACHE)



def _pagina_whatsapp(request, conversa_id, *, texto="", erro=None, status_code=200):
    from ..addons.mooduo_whatsapp import chat_envio_manual as ENV
    from ..addons.mooduo_whatsapp import chat_ponte as WA
    from ..uuid7 import uuid7

    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        registro = WA.ficha(env, ctx, conversa_id)
        if not registro:
            raise HTTPException(404)
        mensagens = WA.mensagens(env, conversa_id)
        bloqueio = WA.erro_resposta(env, registro)
    resposta = render(request, "chat_whatsapp.html", ctx, registro=registro, mensagens=mensagens,
                      bloqueio=bloqueio, chave=uuid7(), erro=erro, texto=texto,
                      simula=WA.simulacao_ligada(), real=ENV.habilitado())
    resposta.status_code = status_code
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


@router.get("/chat/whatsapp/{conversa_id}")
def whatsapp_conversa(request: Request, conversa_id: uuid.UUID):
    return _pagina_whatsapp(request, conversa_id)


@router.post("/chat/whatsapp/{conversa_id}/rascunho")
async def whatsapp_rascunho(request: Request, conversa_id: uuid.UUID):
    from ..addons.mooduo_whatsapp import chat_ponte as WA

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    form = await request.form()
    chave, texto = _uuid(form.get("chave")), str(form.get("corpo", ""))
    with env_of(ctx) as env:
        _exigir_chat(env)
        if not WA.ficha(env, ctx, conversa_id):
            raise HTTPException(404)
        operacao = WA.simular_resposta if form.get("acao") == "simular" else WA.salvar_rascunho
        ok, erro = operacao(env, ctx, conversa_id, chave, texto) if chave else (
            False, "Abra a conversa novamente antes de salvar.",
        )
    if not ok:
        return _pagina_whatsapp(request, conversa_id, texto=texto[:4096], erro=erro, status_code=422)
    return RedirectResponse(f"/chat/whatsapp/{conversa_id}", 303)



@router.post("/chat/whatsapp/{conversa_id}/responder")
async def whatsapp_responder(request: Request, conversa_id: uuid.UUID):
    from starlette.concurrency import run_in_threadpool

    from ..addons.mooduo_whatsapp import chat_envio_manual as ENV
    from ..addons.mooduo_whatsapp import chat_ponte as WA

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    if not ENV.habilitado():
        raise HTTPException(404)
    form = await request.form()
    chave, texto = _uuid(form.get("chave")), str(form.get("corpo", ""))

    def responder():
        with env_of(ctx) as env:
            _exigir_chat(env)
            if not WA.ficha(env, ctx, conversa_id):
                raise HTTPException(404)
            rid, aviso = ENV.reservar(env, ctx, conversa_id, chave, texto) if chave else (
                None, "Abra a conversa novamente antes de responder.",
            )
        # The first transaction committed before a request leaves this process.
        if not rid:
            return aviso
        with env_of(ctx) as env:
            _exigir_chat(env)
            return ENV.despachar(env, ctx, conversa_id, rid)

    aviso = await run_in_threadpool(responder)
    if aviso:
        toast(request, "warning", aviso)
    return RedirectResponse(f"/chat/whatsapp/{conversa_id}", 303)


# ------------------------------------------------------------------ manual Evolution inbox; no automatic sending or history import
@router.get("/chat/evolution", response_class=HTMLResponse)
def evolution_chat_home(request: Request, q: str = ""):
    return _pagina(request, q=q, modo="evolution")


@router.get("/chat/evolution/estado")
def evolution_chat_estado(request: Request, q: str = "", conversa: uuid.UUID | None = None):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            from . import evolution_inbox as INBOX

            resumo, ficha = INBOX.carregar(env, request, q[:100], conversa)
    except EVO.ChatErro:
        raise HTTPException(404, "Chat Evolution indisponível") from None
    return JSONResponse({"resumo": resumo, "conversa": ficha}, headers={"Cache-Control": "private, no-store"})


@router.post("/chat/evolution/{cid}/lidas")
async def evolution_chat_lidas(request: Request, cid: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from . import evolution_inbox as INBOX

    INBOX.exigir_csrf(request)
    payload = await INBOX.ler_json(request, ("snapshot", "entradas"))
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            INBOX.marcar_visiveis(env, request, cid, payload["snapshot"], payload["entradas"])
    except (EVO.ChatErro, AccessError):
        raise HTTPException(404, "Conversa indisponível.") from None
    return JSONResponse({"ok": True}, headers={"Cache-Control": "private, no-store"})


@router.post("/chat/evolution/{cid}/favorita")
async def evolution_chat_favorita(request: Request, cid: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from . import evolution_inbox as INBOX

    INBOX.exigir_csrf(request)
    payload = await INBOX.ler_json(request, ("favorita",))
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            INBOX.favoritar(env, cid, payload["favorita"])
    except (EVO.ChatErro, AccessError):
        raise HTTPException(404, "Conversa indisponível.") from None
    return JSONResponse({"favorita": payload["favorita"]}, headers={"Cache-Control": "private, no-store"})


@router.post("/chat/evolution/vincular")
async def evolution_chat_vincular(request: Request):
    from starlette.concurrency import run_in_threadpool

    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from ..addons.mooduo_whatsapp.cloud_api import WhatsAppErro

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()

    def vincular():
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.vincular(env, confirmar=form.get("confirmar") == "1")
        # Commit the account binding before setting the external webhook.
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.configurar_recebimento(env)

    try:
        await run_in_threadpool(vincular)
        toast(request, "success", "WhatsApp vinculado e recebimento configurado.")
    except (EVO.ChatErro, WhatsAppErro) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/chat/evolution", 303)



@router.post("/chat/evolution/recebimento")
async def evolution_chat_recebimento(request: Request):
    from starlette.concurrency import run_in_threadpool

    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from ..addons.mooduo_whatsapp.cloud_api import WhatsAppErro

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    if form.get("confirmar") != "1":
        raise HTTPException(422, "Confirme a configuração de recebimento.")

    def configurar():
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.configurar_recebimento(env)

    try:
        await run_in_threadpool(configurar)
        toast(request, "success", "Recebimento configurado.")
    except (EVO.ChatErro, WhatsAppErro) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/chat/evolution", 303)


@router.get("/chat/evolution/clientes")
def evolution_chat_clientes(request: Request, q: str = ""):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            clientes = EVO.buscar_clientes(env, q)
    except EVO.ChatErro:
        raise HTTPException(404, "Cadastro indisponível") from None
    return JSONResponse({"clientes": clientes}, headers={"Cache-Control": "private, no-store"})


@router.get("/chat/evolution/clientes/{parceiro}")
def evolution_chat_cliente_telefones(request: Request, parceiro: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            telefones = EVO.telefones_cliente(env, parceiro)
    except EVO.ChatErro:
        raise HTTPException(404, "Cliente ou telefone indisponível") from None
    return JSONResponse({"telefones": telefones}, headers={"Cache-Control": "private, no-store"})


@router.post("/chat/evolution/novo")
async def evolution_chat_novo(request: Request):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            parceiro = form.get("parceiro")
            numero = str(form.get("numero") or "")
            campo = str(form.get("campo") or "") or None
            if parceiro:
                pid = _uuid(parceiro)
                if not pid or numero:
                    raise EVO.ChatErro("Escolha cliente e telefone cadastrado, ou informe um número.")
                conversa = EVO.iniciar(env, pid, campo)
            elif campo:
                raise EVO.ChatErro("Selecione o cliente antes de escolher o telefone.")
            else:
                conversa = EVO.iniciar_numero(env, numero)
    except EVO.ChatErro as exc:
        toast(request, "error", str(exc))
        return RedirectResponse("/chat/evolution", 303)
    return RedirectResponse(f"/chat/evolution/{conversa}", 303)


@router.post("/chat/evolution/autorizacoes")
async def evolution_chat_autorizacoes(request: Request):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from .csrf import CSRFMiddleware

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    esperado, recebido = request.session.get("csrf"), form.get("evo_csrf")
    headers = {k.lower(): v for k, v in request.scope.get("headers", [])}
    if (not request.session.get("uid") or not isinstance(esperado, str) or not esperado
            or not isinstance(recebido, str) or not hmac.compare_digest(esperado, recebido)
            or request.headers.get("authorization") or request.headers.get("origin") == "null"
            or request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")
            or CSRFMiddleware._origem_estranha(headers)):
        raise HTTPException(403, "Sessão ou origem inválida.")
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            total = EVO.registrar_autorizacoes(env, form.get("numeros"), confirmar=form.get("confirmar") == "1")
        toast(request, "success", f"Autorizações registradas para {total} número(s).")
    except EVO.ChatErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/chat/evolution", 303)


@router.get("/chat/evolution/{cid}", response_class=HTMLResponse)
def evolution_chat_conversa(request: Request, cid: uuid.UUID, q: str = ""):
    return _pagina(request, q=q, modo="evolution", evo_id=cid)


@router.post("/chat/evolution/{cid}/perfil")
async def evolution_chat_perfil(request: Request, cid: uuid.UUID):
    """One exact existing conversation; CSRF middleware and fresh scope at every stage."""
    from starlette.concurrency import run_in_threadpool

    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from ..addons.mooduo_whatsapp import evolution_chat_profiles as P

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)

    def consultar():
        with env_of(ctx) as env:
            _exigir_chat(env)
            claim = P.reserve(env, cid)
        if not claim:
            return False
        with env_of(ctx) as env:
            _exigir_chat(env)
            if not P.confirm(env, claim):
                return False
        result = P.resolve(claim)
        with env_of(ctx) as env:
            _exigir_chat(env)
            return P.finish(env, claim, result)

    try:
        atualizado = await run_in_threadpool(consultar)
    except (EVO.ChatErro, AccessError):
        raise HTTPException(404, "Perfil indisponível") from None
    return JSONResponse({"atualizado": atualizado}, headers={"Cache-Control": "private, no-store"})


@router.get("/chat/evolution/{cid}/foto")
def evolution_chat_foto(request: Request, cid: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            mime, dados = EVO.foto_cadastro(env, cid)
    except (EVO.ChatErro, AccessError):
        raise HTTPException(404, "Foto indisponível") from None
    return Response(dados, media_type=mime, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Cross-Origin-Resource-Policy": "same-origin",
    })


@router.api_route("/chat/evolution/{cid}/midia/{item}", methods=["GET", "HEAD"])
def evolution_chat_midia(request: Request, cid: uuid.UUID, item: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            mime, dados, tipo = EVO.arquivo_midia(env, cid, item)
    except EVO.ChatErro:
        raise HTTPException(404, "Mídia indisponível") from None
    extensions = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
                  "audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/webm": "webm", "text/plain": "txt"}
    if (mime not in extensions or tipo not in ("imagem", "audio", "documento")
            or (tipo == "documento" and mime != "text/plain")
            or (tipo == "imagem" and not mime.startswith("image/"))
            or (tipo == "audio" and not mime.startswith("audio/"))):
        raise HTTPException(404, "Mídia indisponível")
    headers = {"Cache-Control": "private, no-store", "Pragma": "no-cache", "Accept-Ranges": "bytes",
               "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
               "Cross-Origin-Resource-Policy": "same-origin",
               "Content-Disposition": f'{"attachment" if tipo == "documento" else "inline"}; filename="{tipo}.{extensions[mime]}"'}
    size = len(dados)
    if request.method == "HEAD":
        return Response(status_code=200, media_type=mime, headers={**headers, "Content-Length": str(size)})
    intervalo = request.headers.get("range")
    if intervalo is not None:
        rng = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", intervalo.strip())
        start, end = -1, -1
        if rng:
            a, b = rng.groups()
            if a:
                start, end = int(a), min(int(b), size - 1) if b else size - 1
            elif b and int(b) > 0:
                start, end = max(0, size - int(b)), size - 1
        if not 0 <= start <= end < size:
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        return Response(content=dados[start:end + 1], status_code=206, media_type=mime,
                        headers={**headers, "Content-Range": f"bytes {start}-{end}/{size}"})
    return Response(content=dados, media_type=mime, headers=headers)


@router.post("/chat/evolution/{cid}/midia/{item}/recuperar")
async def evolution_chat_recuperar_midia(request: Request, cid: uuid.UUID, item: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from ..addons.mooduo_whatsapp import evolution_chat_media_selected as SELECTED
    from . import evolution_inbox as INBOX

    # Strict session/origin protection, including if global CSRF is set to log-only.
    INBOX.exigir_csrf(request)
    payload = await INBOX.ler_json(request, ("nonce", "confirmar"))
    nonce = _uuid(payload["nonce"])
    if (not nonce or str(nonce) != payload["nonce"] or payload["confirmar"] is not True):
        raise HTTPException(422, "Confirme a mídia selecionada.")
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            result = SELECTED.solicitar(env, cid, item, nonce, confirmar=True)
    except EVO.ChatErro:
        raise HTTPException(409, "Recuperação indisponível. Atualize a conversa.") from None
    except AccessError:
        raise HTTPException(404, "Mídia indisponível.") from None
    return JSONResponse({"estado": result}, status_code=202, headers={"Cache-Control": "private, no-store"})


@router.post("/chat/evolution/{cid}/mensagens/{item}/conferencia")
async def evolution_chat_conferencia(request: Request, cid: uuid.UUID, item: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    nonce = _uuid(form.get("chave"))
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.registrar_conferencia(env, cid, item, nonce, confirmar=form.get("confirmar") == "1")
        toast(request, "success", "Conferência registrada. A mensagem anterior não será reenviada.")
    except EVO.ChatErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/chat/evolution/{cid}", 303)


@router.post("/chat/evolution/{cid}/mensagens/{item}/cancelamento")
async def evolution_chat_cancelamento(request: Request, cid: uuid.UUID, item: uuid.UUID):
    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    nonce = _uuid(form.get("chave"))
    modo = form.get("modo")
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.cancelar_tentativa(env, cid, item, nonce, modo=modo, confirmar=form.get("confirmar") == "1")
        toast(request, "success", "Decisão registrada. A tentativa anterior não será reenviada.")
    except EVO.ChatErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/chat/evolution/{cid}", 303)



@router.post("/chat/evolution/{cid}/anexos")
async def evolution_chat_anexo(request: Request, cid: uuid.UUID):
    """One explicitly selected file; require the session CSRF header even in
    permissive middleware configurations. No URL or arbitrary form fields."""
    from starlette.concurrency import run_in_threadpool
    from starlette.datastructures import UploadFile

    from ..addons.mooduo_whatsapp import evolution_chat as EVO
    from ..addons.mooduo_whatsapp import evolution_chat_outbound_media as OUT
    from ..addons.mooduo_whatsapp import evolution_chat_outbound_media_lab as M
    from ..addons.mooduo_whatsapp import evolution_chat_transport as T
    from .evolution_inbox import exigir_csrf

    exigir_csrf(request)
    env_of, _fe, load_context, _render, _toast = _web()
    ctx = load_context(request)
    limite = M.MAX_BYTES + 16384
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.ficha(env, cid)
            if not OUT.disponivel(env):
                raise EVO.ChatErro("Envio de anexos indisponível.")
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise HTTPException(415, "Selecione um arquivo local.")
        tamanho = request.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,10}", tamanho) or not 0 < int(tamanho) <= limite:
            raise HTTPException(413, "Anexo acima de 4 MiB.")
        corpo = bytearray()
        async for parte in request.stream():
            if len(corpo) + len(parte) > limite:
                raise HTTPException(413, "Anexo acima de 4 MiB.")
            corpo.extend(parte)
        if len(corpo) != int(tamanho):
            raise HTTPException(400, "Upload incompleto.")
        async def receive():
            return {"type": "http.request", "body": bytes(corpo), "more_body": False}
        bounded = Request(request.scope, receive=receive)
        async with bounded.form(max_files=1, max_fields=4, max_part_size=4096) as form:
            fields = {"arquivo", "chave", "origem", "confirmar", "consentimento"}
            if set(form.keys()) - fields or any(len(form.getlist(k)) != 1 for k in form.keys()):
                raise HTTPException(400, "Campos de anexo inválidos.")
            arquivo = form.get("arquivo")
            nonce = _uuid(form.get("chave"))
            origem = form.get("origem")
            if (not isinstance(arquivo, UploadFile) or not nonce or origem not in ("arquivo", "camera", "microfone")
                    or form.get("confirmar") != "1"):
                raise HTTPException(400, "Confirme o anexo selecionado.")
            dados = await arquivo.read(M.MAX_BYTES + 1)
            nome = arquivo.filename or ""
            # Never use the path/name as a storage key or as a provider filename.
            if len(nome)>255 or "/" in nome or "\\" in nome or any(ord(v)<32 for v in nome) or "." not in nome:
                raise HTTPException(400, "Nome de arquivo inválido.")
            nome = "arquivo." + nome.rsplit(".", 1)[1].lower()
            mime = arquivo.content_type
            if mime in ("audio/ogg; codecs=opus", "audio/ogg;codecs=opus"):
                mime = "audio/ogg"
            estado = await run_in_threadpool(OUT.enviar, user_id=ctx["user"]["id"], company_id=ctx["company_id"],
                                            conversa=cid, nonce=nonce, dados=dados, mime=mime,
                                            nome=nome, origem=origem, confirmar=True,
                                            consentimento=form.get("consentimento") == "1")
        return JSONResponse({"estado": estado}, headers={"Cache-Control": "private, no-store"})
    except (EVO.ChatErro, M.AnexoErro, T.ContratoErro) as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/chat/evolution/{cid}/mensagens")
async def evolution_chat_responder(request: Request, cid: uuid.UUID):
    from starlette.concurrency import run_in_threadpool

    from ..addons.mooduo_whatsapp import evolution_chat as EVO

    env_of, _fe, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    nonce = _uuid(form.get("chave"))
    try:
        with env_of(ctx) as env:
            _exigir_chat(env)
            EVO.ficha(env, cid)
        if not nonce:
            raise EVO.ChatErro("Abra a conversa novamente antes de responder.")
        estado = await run_in_threadpool(EVO.enviar, user_id=ctx["user"]["id"], company_id=ctx["company_id"],
                                         conversa=cid, nonce=nonce, corpo=str(form.get("corpo") or ""),
                                         consentimento=form.get("consentimento") == "1")
        if estado == "aceito":
            toast(request, "success", "Mensagem aceita pelo WhatsApp.")
        elif estado == "incerto":
            toast(request, "warning", EVO.INCERTO)
        elif estado == "resolvido_manual":
            toast(request, "warning", "Tentativa conferida manualmente; não reenviada.")
        else:
            toast(request, "error", "A mensagem não foi enviada.")
    except EVO.ChatErro as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/chat/evolution/{cid}", 303)


@router.get("/chat/{cid}", response_class=HTMLResponse)
def canal(request: Request, cid: uuid.UUID, q: str = "", pagina: int = 0, fixadas: int = 0, anexos: int = 0,
          buscar: str = "", responder: str = ""):
    modo = "fixadas" if fixadas else "anexos" if anexos else "buscar" if buscar.strip() else ""
    return _pagina(request, cid, q, pagina, modo=modo, busca=buscar, responder=responder)


# ------------------------------------------------------------------ formulário do canal (novo e editar)
def _form(request: Request, cid):
    env_of, _fe, load_context, render, _toast = _web()
    CH = _ch()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_chat(env)
        if CH.eh_portal(env):                              # portal não cria nem edita canal
            return RedirectResponse("/chat", status_code=303)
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


@router.post("/chat/direto")
async def direto_abrir(request: Request):
    """Mensagem direta com outra pessoa: abre a que já existe ou cria uma."""
    form = await request.form()
    CH = _ch()
    usuario = str(form.get("usuario") or "")
    return _acao(request, lambda cid: f"/chat/{cid}", lambda env: CH.abrir_direto(env, usuario), None, erro_volta="/chat")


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
                 "Canal salvo.", erro_volta=f"/chat/{cid}/editar", canal=cid)


@router.post("/chat/{cid}/renomear")
async def canal_renomear(request: Request, cid: uuid.UUID):
    form = await request.form()
    nome = str(form.get("nome") or "")
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.renomear(env, cid, nome), "Nome do canal trocado.",
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/convidar")
async def canal_convidar(request: Request, cid: uuid.UUID):
    form = await request.form()
    ids = form.getlist("membro")
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.convidar(env, cid, ids),
                 lambda n: "Pessoas convidadas para o canal." if n else "Essas pessoas já estavam no canal.",
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/silenciar")
async def canal_silenciar(request: Request, cid: uuid.UUID):
    """Silencia (valor=1) ou volta a avisar (valor=0) nesta conversa."""
    form = await request.form()
    silenciar = str(form.get("valor") or "") == "1"
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.silenciar(env, cid, silenciar),
                 lambda v: "Avisos desligados nesta conversa." if v else "Avisos ligados de novo.", erro_volta=f"/chat/{cid}", canal=cid)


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
                 lambda n: "Você saiu do canal." if n else "Você não era membro deste canal.", erro_volta=f"/chat/{cid}", canal=cid)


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
    responde_a = str(form.get("responde_a") or "") or None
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
    return _acao(request, f"/chat/{cid}#fim",
                 lambda env: CH.postar(env, cid, corpo, anexos=arquivos, responde_a=responde_a), None,
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/reagir")
async def mensagem_reagir(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    form = await request.form()
    emoji = str(form.get("emoji") or "")
    CH = _ch()
    return _acao(request, f"/chat/{cid}#m-{mid}", lambda env: CH.reagir(env, cid, mid, emoji), None,
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/fixar")
async def mensagem_fixar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}#m-{mid}", lambda env: CH.fixar(env, cid, mid, True), "Mensagem fixada.",
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/desfixar")
async def mensagem_desfixar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}#m-{mid}", lambda env: CH.fixar(env, cid, mid, False), "Mensagem desfixada.",
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/favoritar")
async def mensagem_favoritar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}#m-{mid}", lambda env: CH.favoritar(env, cid, mid, True), "Mensagem favoritada.",
                 erro_volta=f"/chat/{cid}", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/desfavoritar")
async def mensagem_desfavoritar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}#m-{mid}", lambda env: CH.favoritar(env, cid, mid, False),
                 "Mensagem tirada das favoritas.", erro_volta=f"/chat/{cid}", canal=cid)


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
    return _acao(request, f"/chat/{cid}", lambda env: CH.editar_mensagem(env, mid, corpo, canal_id=cid), "Mensagem editada.", canal=cid)


@router.post("/chat/{cid}/mensagens/{mid}/apagar")
async def mensagem_apagar(request: Request, cid: uuid.UUID, mid: uuid.UUID):
    CH = _ch()
    return _acao(request, f"/chat/{cid}", lambda env: CH.apagar_mensagem(env, mid, canal_id=cid), "Mensagem apagada.", canal=cid)
