"""Configurações › Comunicação: painel (situação e e-mail de teste), servidor SMTP da empresa, e-mails (fila e enviados,
com reenvio), modelos editáveis e descadastros (LGPD). Mais a página pública de descadastro (/email/sair/…).

As listas e fichas são as telas genéricas (records) com as visões de ``mooduo_email/views``. A regra fica em
``mooduo_email.servico``; aqui só se chama.
"""

from __future__ import annotations

import html as _html
import os
import uuid

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_email import servico as EM
from .records import CONFIG, _admin_cfg, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()

BASE = "/configuracoes/email"
SERVIDORES = BASE + "/servidores"
MENSAGENS = BASE + "/mensagens"
MODELOS = BASE + "/modelos"
DESCADASTROS = BASE + "/descadastros"


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, load_context, render, toast, friendly_error


# --------------------------------------------------------------------------- telas genéricas
def _botoes_servidor(rec) -> list[dict]:
    return [{"url": f"{SERVIDORES}/{rec.id}/testar", "label": "Testar conexão", "primary": True},
            {"url": f"{BASE}#teste", "label": "Enviar e-mail de teste", "method": "get"}]


def _botoes_mensagem(rec) -> list[dict]:
    b = []
    if rec.estado == "rascunho":
        b.append({"url": f"{MENSAGENS}/{rec.id}/enviar", "label": "Enviar", "primary": True})
    if rec.estado in ("erro", "cancelado", "enviado"):
        b.append({"url": f"{MENSAGENS}/{rec.id}/reenviar", "label": "Reenviar", "primary": rec.estado == "erro",
                  "confirm": "O e-mail volta para a fila e sai de novo para os mesmos destinatários."
                  if rec.estado == "enviado" else None})
    if rec.estado in ("fila", "rascunho", "erro"):
        b.append({"url": f"{MENSAGENS}/{rec.id}/cancelar", "label": "Cancelar envio",
                  "confirm": "O e-mail não será enviado.", "confirm_title": "Cancelar este e-mail?"})
    return b


def _garantir_modelos(env):
    EM.garantir_modelos(env)


CONFIG.update({
    "email.servidor": _admin_cfg(
        SERVIDORES, "Servidores de e-mail", "servidor de e-mail", "servidores de e-mail", "Cadastrar servidor",
        flow_buttons=_botoes_servidor,
        empty_text="Sem servidor cadastrado, a empresa usa o servidor próprio do Mooduo. Cadastre o Gmail, Outlook, "
                   "Amazon SES, Brevo, Locaweb ou outro SMTP para enviar com o e-mail da empresa.",
        archive_one="deixa de ser usado; a empresa volta a enviar pelo servidor próprio do Mooduo.",
        archive_many="Os servidores selecionados deixam de ser usados."),
    "email.mensagem": {**_admin_cfg(
        MENSAGENS, "E-mails", "e-mail", "e-mails", "Escrever e-mail", flow_buttons=_botoes_mensagem, no_archive=True,
        select=True, stages=[("rascunho", "Rascunho"), ("fila", "Na fila"), ("enviado", "Enviado"), ("erro", "Erro")],
        bulk_buttons=[("Reenviar", MENSAGENS + "/reenviar")],
        empty_text="Os e-mails que o sistema envia (agenda, cobrança, nota fiscal, recibo, orçamento, avisos) aparecem "
                   "aqui, com a situação de cada um."), "active_field": None},
    "email.modelo": _admin_cfg(
        MODELOS, "Modelos de e-mail", "modelo de e-mail", "modelos de e-mail", "Cadastrar modelo",
        antes_lista=_garantir_modelos,
        empty_text="Os modelos que vêm com o sistema aparecem aqui para você editar o texto.",
        archive_one="deixa de ser usado; o sistema volta a usar o texto padrão deste tipo de e-mail.",
        archive_many="Os modelos selecionados deixam de ser usados."),
    "email.descadastro": _admin_cfg(
        DESCADASTROS, "Descadastros (LGPD)", "descadastro", "descadastros", "Cadastrar e-mail",
        empty_text="Quem clica em Descadastre-se num e-mail de marketing aparece aqui e não recebe mais marketing.",
        archive_one="volta a receber e-mail de marketing.", archive_many="Os e-mails selecionados voltam a receber marketing."),
})


def _rotas(model: str, base: str) -> None:
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


# --------------------------------------------------------------------------- painel
@router.get(BASE, response_class=HTMLResponse)
def painel(request: Request):
    env_of, load_context, render, _toast, _fe = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        sit = EM.situacao(env)
        from ..orm import Filter

        M = env["email.mensagem"]
        contagem = {e: M.search_count(Filter.eq("estado", e)) for e in ("fila", "erro", "enviado", "rascunho")}
        emp = EM._empresa(env)
        login = ctx["user"].get("login") or ""
        sugestao = login if "@" in login else emp.get("email") or ""
    return render(request, "email_painel.html", ctx, sit=sit, contagem=contagem, sugestao=sugestao,
                  is_admin=ctx["user"]["is_admin"], caixa_teste=os.getenv("MOODUO_EMAIL_CAIXA_TESTE_URL") or "",
                  links={"servidores": SERVIDORES, "mensagens": MENSAGENS, "modelos": MODELOS, "descadastros": DESCADASTROS})


@router.post(BASE + "/teste")
def enviar_teste(request: Request, para: str = Form("")):
    env_of, load_context, _render, toast, friendly_error = _web()
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores enviam o e-mail de teste.")
        return RedirectResponse(BASE, status_code=303)
    try:
        with env_of(ctx) as env:
            msg = EM.enviar_teste(env, para)
            estado, erro, via, mid = msg.estado, msg.ultimo_erro, msg.servidor_usado, msg.id
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(BASE, status_code=303)
    if estado == "enviado":
        toast(request, "success", f"E-mail de teste enviado para {para} por {via}.")
    else:
        toast(request, "error", f"O e-mail de teste não saiu: {erro} Ele ficou na fila e o sistema tenta de novo.")
    return RedirectResponse(f"{MENSAGENS}/{mid}", status_code=303)


@router.post(SERVIDORES + "/{rid:uuid}/testar")
def testar_servidor(request: Request, rid: uuid.UUID):
    env_of, load_context, _render, toast, friendly_error = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            srv = env["email.servidor"].browse([rid])
            if not srv:
                raise EM.EmailErro("Servidor não encontrado nesta empresa.")
            texto = EM.testar_servidor(env, srv)
        toast(request, "success", texto + " Nada foi enviado.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    return RedirectResponse(f"{SERVIDORES}/{rid}", status_code=303)


_SITUACAO = {"rascunho": "rascunho", "fila": "na fila", "enviando": "enviando", "enviado": "enviado", "erro": "com erro",
             "cancelado": "cancelado"}


def _acao_mensagem(request: Request, rid: uuid.UUID, acao: str):
    env_of, load_context, _render, toast, friendly_error = _web()
    ctx = load_context(request)
    destino = rid
    try:
        with env_of(ctx) as env:
            msg = env["email.mensagem"].browse([rid])
            if not msg:
                raise EM.EmailErro("E-mail não encontrado nesta empresa.")
            if acao == "enviar":
                if msg.estado != "rascunho":
                    raise EM.EmailErro(f"Este e-mail não é mais um rascunho (situação: {_SITUACAO.get(msg.estado, msg.estado)}). "
                                       "Use Reenviar se quiser mandar de novo.")
                msg.write({"estado": "fila", "proxima_tentativa": None})
                EM._log(env, msg, "Na fila", EM._usuario(env))
                ok = EM.enviar_uma(env, msg)
                msg = env["email.mensagem"].browse([rid])
                toast(request, "success" if ok else "error",
                      "E-mail enviado." if ok else f"Não saiu agora: {msg.ultimo_erro} O sistema tenta de novo.")
            elif acao == "reenviar":
                novo = EM.reenviar(env, msg)
                destino = novo.id
                toast(request, "success", "E-mail de volta na fila. Sai na próxima volta do envio (em até 1 minuto).")
            else:
                if msg.estado not in ("fila", "rascunho", "erro"):
                    raise EM.EmailErro(f"Este e-mail não pode mais ser cancelado (situação: {_SITUACAO.get(msg.estado, msg.estado)}).")
                EM.cancelar(env, msg)
                toast(request, "success", "Envio cancelado.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    return RedirectResponse(f"{MENSAGENS}/{destino}", status_code=303)


@router.post(MENSAGENS + "/{rid:uuid}/enviar")
def mensagem_enviar(request: Request, rid: uuid.UUID):
    return _acao_mensagem(request, rid, "enviar")


@router.post(MENSAGENS + "/{rid:uuid}/reenviar")
def mensagem_reenviar(request: Request, rid: uuid.UUID):
    return _acao_mensagem(request, rid, "reenviar")


@router.post(MENSAGENS + "/{rid:uuid}/cancelar")
def mensagem_cancelar(request: Request, rid: uuid.UUID):
    return _acao_mensagem(request, rid, "cancelar")


@router.post(MENSAGENS + "/reenviar")
async def mensagens_reenviar_lote(request: Request):
    env_of, load_context, _render, toast, friendly_error = _web()
    from .app import plural

    ctx = load_context(request)
    form = await request.form()
    ids = [i for i in form.getlist("ids") if i]
    n, recusados, ja_na_fila = 0, [], 0
    try:
        with env_of(ctx) as env:
            for i in ids:
                try:
                    msg = env["email.mensagem"].browse([uuid.UUID(i)])
                except ValueError:
                    continue
                if not msg:
                    continue
                if msg.estado in ("fila", "enviando"):
                    ja_na_fila += 1
                    continue
                try:
                    EM.reenviar(env, msg)
                    n += 1
                except EM.EmailErro as exc:
                    recusados.append(str(exc))
        if n:
            texto = f"{n} {plural(n, 'e-mail voltou', 'e-mails voltaram')} para a fila."
            if recusados:
                texto += f" {len(recusados)} não {plural(len(recusados), 'voltou', 'voltaram')}: {recusados[0]}"
            toast(request, "success", texto)
        elif recusados:
            toast(request, "error", recusados[0])
        elif ja_na_fila:
            toast(request, "success", "Os e-mails selecionados já estão na fila.")
        else:
            toast(request, "error", "Marque os e-mails que quer reenviar.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    return RedirectResponse(MENSAGENS, status_code=303)

for _m, _b in (("email.servidor", SERVIDORES), ("email.mensagem", MENSAGENS), ("email.modelo", MODELOS),
               ("email.descadastro", DESCADASTROS)):
    _rotas(_m, _b)


# --------------------------------------------------------------------------- descadastro público (sem login)
def _pagina(titulo: str, corpo: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{_html.escape(titulo)}</title><style>body{{font-family:Arial,Helvetica,sans-serif;background:#f4f4f5;color:#18181b;
margin:0;padding:40px 16px}}main{{max-width:480px;margin:0 auto;background:#fff;border-radius:8px;padding:28px}}
button{{background:#18181b;color:#fff;border:0;border-radius:6px;padding:10px 18px;font-size:15px;cursor:pointer}}</style>
</head><body><main><h1 style="font-size:20px">{_html.escape(titulo)}</h1>{corpo}</main></body></html>""",
        status_code=status)


def _empresa_nome(cid) -> str:
    from .. import db

    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        return EM._empresa(env)["nome"]


@router.get("/email/sair/{token}", response_class=HTMLResponse)
def sair_pagina(token: str):
    dados = EM.ler_token(token)
    if not dados:
        return _pagina("Link inválido", "<p>Este link de descadastro não é válido.</p>", 404)
    cid, email = dados
    nome = _html.escape(_empresa_nome(uuid.UUID(cid)) or "esta empresa")
    return _pagina("Não receber mais e-mails",
                   f"<p>Confirme para que <b>{_html.escape(email)}</b> deixe de receber e-mails de marketing de "
                   f"<b>{nome}</b>. Avisos do seu atendimento (como horário, nota fiscal e cobrança) continuam.</p>"
                   f'<form method="post"><button type="submit">Confirmar descadastro</button></form>')


@router.post("/email/sair/{token}", response_class=HTMLResponse)
def sair_confirmar(token: str):
    from .. import db

    dados = EM.ler_token(token)
    if not dados:
        return _pagina("Link inválido", "<p>Este link de descadastro não é válido.</p>", 404)
    cid, email = dados
    with db.pooled_env(user_id=None, company_id=uuid.UUID(cid), company_ids=[uuid.UUID(cid)]) as env:
        EM.descadastrar(env, email, origem="link")
    return _pagina("Pronto", f"<p><b>{_html.escape(email)}</b> não vai mais receber e-mails de marketing.</p>")
