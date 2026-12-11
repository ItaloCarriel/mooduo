"""Administração e recebimento de diagnósticos da Evolution; não envia mensagens nem aciona IA."""
from __future__ import annotations

import json
import re
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import db
from ..addons.mooduo_settings import models as S
from ..addons.mooduo_whatsapp_evolution import envio as E

router = APIRouter()
BASE = "/whatsapp-evolution"
HOOK = "/api/v1/evolution/webhook"
KEYS = ("servicos.wa_url", "servicos.wa_instancia", "servicos.wa_chave", "servicos.usar_evolution")
EVENTOS = {"messages.upsert": "Mensagem recebida", "messages.update": "Estado da mensagem",
           "connection.update": "Estado da conexão"}
PAGE = 50


def _admin(request):
    from .app import load_context

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return ctx


def _env(ctx):
    return db.pooled_env(user_id=ctx["user"]["id"], company_id=ctx["company_id"], company_ids=[ctx["company_id"]])


def _render(request, ctx, template, **data):
    from .app import render

    response = render(request, template, ctx, base=BASE, **data)
    response.headers["Cache-Control"] = "no-store"
    return response


def _voltar(path):
    return RedirectResponse(BASE + path, status_code=303)


@router.get(BASE)
def conexoes(request: Request, q: str = "", f: str = ""):
    ctx = _admin(request)
    q = q.strip()[:120]
    with _env(ctx) as env:
        v = S.get_values(env, list(KEYS))
    status = "Configurada" if all(v[k] for k in KEYS[:3]) else "Incompleta"
    envio = bool(v[KEYS[3]])
    corresponde = not q or q.casefold() in " ".join((ctx["active_company"], str(v[KEYS[1]] or ""),
                                                      status)).casefold()
    visivel = corresponde and (f not in ("ativado", "desativado") or envio == (f == "ativado"))
    return _render(request, ctx, "evolution_conexoes.html", q=q, f=f, visivel=visivel,
                   instancia=v[KEYS[1]], status=status, envio=envio)


def _config(request, ctx, erros=(), entrada=None):
    with _env(ctx) as env:
        valores = S.get_values(env, list(KEYS))
    chave_definida = bool(valores.pop(KEYS[2]))
    valores.update(entrada or {})
    return _render(request, ctx, "evolution_conexao_form.html", valores=valores,
                   chave_definida=chave_definida, erros=erros)


@router.get(BASE + "/conexao")
def conexao(request: Request):
    return _config(request, _admin(request))


@router.post(BASE + "/conexao")
async def salvar_conexao(request: Request):
    ctx = _admin(request)
    form = await request.form()
    valores, erros = {}, []
    for key in KEYS:
        raw = S.LIMPAR if key == KEYS[2] and form.get("limpar_chave") else form.get(key)
        try:
            valores[key] = S.definition(key).parse(raw)
        except ValueError as exc:
            erros.append(str(exc))
    if erros:
        return _config(request, ctx, erros, {k: v for k, v in valores.items() if k != KEYS[2]})
    with _env(ctx) as env:
        S.set_values(env, valores)
    return _voltar("")


def _webhook(request, ctx, chave=None):
    with _env(ctx) as env:
        estado = env.conn.execute("SELECT ativo FROM evo_webhook WHERE company_id=%s",
                                  (env.company_id,)).fetchone()
        ultimo = env.conn.execute(
            "SELECT max(recebido_em) FROM evo_webhook_evento WHERE company_id=%s AND origem='evolution'",
            (env.company_id,)).fetchone()[0]
    return _render(request, ctx, "evolution_webhook.html", habilitado=bool(estado and estado[0]),
                   criado=bool(estado), ultimo=ultimo, chave=chave,
                   caminho=f"{HOOK}/{ctx['company_id']}")


@router.get(BASE + "/webhooks")
def webhooks(request: Request):
    return _webhook(request, _admin(request))


@router.post(BASE + "/webhooks")
async def salvar_webhook(request: Request):
    ctx = _admin(request)
    form = await request.form()
    acao = form.get("acao")
    nova = None
    with _env(ctx) as env:
        cid = env.company_id
        if acao == "gerar":
            nova = token_urlsafe(32)
            env.conn.execute("""INSERT INTO evo_webhook(company_id,digest,ativo) VALUES (%s,%s,false)
                ON CONFLICT (company_id) DO UPDATE SET digest=EXCLUDED.digest, ativo=false""",
                (cid, sha256(nova.encode()).digest()))
        elif acao == "ativar":
            if not env.conn.execute(
                "SELECT 1 FROM settings_value WHERE key=%s AND company_id=%s AND value IS NOT NULL "
                "AND deleted_at IS NULL", (KEYS[1], cid)).fetchone():
                raise HTTPException(400, "Configure uma instância própria nesta empresa antes de habilitar o webhook.")
            env.conn.execute("UPDATE evo_webhook SET ativo=true WHERE company_id=%s", (cid,))
        elif acao == "desativar":
            env.conn.execute("UPDATE evo_webhook SET ativo=false WHERE company_id=%s", (cid,))
        elif acao == "testar":
            _registrar(env, "connection.update", "teste", uuid4().bytes)
        else:
            raise HTTPException(400)
    if nova:
        return _webhook(request, ctx, nova)
    return _voltar("/eventos" if acao == "testar" else "/webhooks")


def _registrar(env, tipo, origem, identificador):
    env.conn.execute("""DELETE FROM evo_webhook_evento
        WHERE company_id=%s AND recebido_em < now() - interval '30 days'""",(env.company_id,))
    hoje = env.conn.execute(
        "SELECT count(*) FROM evo_webhook_evento WHERE company_id=%s AND recebido_em >= now() - interval '1 hour'",
        (env.company_id,)).fetchone()[0]
    if hoje >= 600:
        raise HTTPException(429)
    env.conn.execute("""INSERT INTO evo_webhook_evento(id,company_id,tipo,origem,dedup)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT(company_id,dedup) DO NOTHING""",
        (uuid4(), env.company_id, tipo, origem, sha256(identificador).digest()))


@router.get(BASE + "/eventos")
def eventos(request: Request, q: str = "", f: str = "", offset: int = 0):
    ctx = _admin(request)
    q = q.strip()[:120]
    offset = min(30000, max(0, offset))
    tipos = [k for k, v in EVENTOS.items() if not q or q.casefold() in (v + " " + k).casefold()]
    with _env(ctx) as env:
        registros = env.conn.execute("""SELECT id,tipo,origem,recebido_em FROM evo_webhook_evento
            WHERE company_id=%s AND tipo=ANY(%s) AND (%s='' OR origem=%s)
            AND recebido_em >= now() - interval '30 days'
            ORDER BY recebido_em DESC,id DESC LIMIT %s OFFSET %s""",
            (env.company_id, tipos, f, f, PAGE + 1, offset)).fetchall()
    return _render(request, ctx, "evolution_eventos.html", q=q, f=f, registros=registros[:PAGE],
                   eventos=EVENTOS, offset=offset, proxima=len(registros)>PAGE, pagina=PAGE)


@router.get(BASE + "/eventos/{evento:uuid}")
def evento(request: Request, evento: UUID):
    ctx = _admin(request)
    with _env(ctx) as env:
        registro = env.conn.execute("""SELECT id,tipo,origem,recebido_em FROM evo_webhook_evento
            WHERE id=%s AND company_id=%s AND recebido_em >= now() - interval '30 days'""",
            (evento,env.company_id)).fetchone()
    if not registro:
        raise HTTPException(404)
    return _render(request, ctx, "evolution_evento_form.html", registro=registro, eventos=EVENTOS)


def _autorizado(env, token, *, travar=False):
    if not E.modulo_instalado(env.conn):
        return False
    query = """SELECT w.digest FROM evo_webhook w JOIN core_company c ON c.id=w.company_id
        WHERE w.company_id=%s AND w.ativo AND c.ativo"""
    if travar:
        query += " FOR UPDATE OF w"
    row = env.conn.execute(query, (env.company_id,)).fetchone()
    return bool(row and compare_digest(bytes(row[0]), sha256(token.encode("ascii")).digest()))


def _checar(cid, token):
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        return _autorizado(env, token)


def _receber(cid, token, payload):
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        if not _autorizado(env, token, travar=True):
            raise HTTPException(404)
        linha = env.conn.execute(
            "SELECT value FROM settings_value WHERE key=%s AND company_id=%s AND deleted_at IS NULL",
            (KEYS[1], cid)).fetchone()
        instancia = linha[0] if linha else None
        if not instancia or payload.get("instance") != instancia:
            raise HTTPException(400)
        tipo = str(payload.get("event", "")).lower().replace("_", ".")
        if tipo not in EVENTOS:
            return
        data = payload.get("data")
        if not isinstance(data, dict):
            raise HTTPException(400)
        if tipo.startswith("messages."):
            key = data.get("key")
            if not isinstance(key, dict):
                return
            if tipo == "messages.upsert" and (key.get("fromMe") is not False or not str(
                key.get("remoteJid", "")).endswith(("@s.whatsapp.net", "@lid"))
            ):
                return
            mid = key.get("id")
            if not isinstance(mid, str) or not 1 <= len(mid) <= 160:
                return
            ident = [tipo, mid]
            if tipo == "messages.update":
                status = str(data.get("status", ""))[:40]
                ident.append(status)
        else:
            ident = [tipo, str(data.get("state", ""))[:40], str(payload.get("date_time", ""))[:60]]
        _registrar(env, tipo, "evolution", json.dumps(ident).encode())


@router.post(HOOK + "/{cid:uuid}")
async def receber(request: Request, cid: UUID):
    token = request.headers.get("x-mooduo-evolution-token", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token) or not await run_in_threadpool(_checar, cid, token):
        raise HTTPException(404)
    corpo = bytearray()
    async for bloco in request.stream():
        if len(corpo) + len(bloco) > 128 * 1024:
            raise HTTPException(413)
        corpo.extend(bloco)
    try:
        payload = json.loads(corpo)
    except (ValueError, UnicodeError):
        raise HTTPException(400) from None
    if not isinstance(payload, dict):
        raise HTTPException(400)
    await run_in_threadpool(_receber, cid, token, payload)
    return Response(status_code=204)
