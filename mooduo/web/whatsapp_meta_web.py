"""Administrative WhatsApp Cloud API screens, isolated from the internal Chat."""
from __future__ import annotations

from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..addons.mooduo_whatsapp.models import STATUS_META
from ..uuid7 import uuid7

router = APIRouter(prefix="/whatsapp-meta")
SECOES = {"modelos": "Modelos", "mensagens": "Mensagens", "contas": "Contas"}
META = dict(STATUS_META)
ENTREGAS = {"sent": "Enviada", "delivered": "Entregue", "read": "Lida", "failed": "Falhou",
            "pendente": "Pendente", "enviada": "Enviada", "erro": "Falhou", "recebida": "Recebida", "descartada": "Descartada"}
COL_MODELO = "id,tipo,nome_meta,idioma,parametros,status_meta,ativo,corpo,botoes"
COL_CONTA = "id,nome,phone_number_id,waba_id,app_id"
WA_PAGINA = 50


def _ctx(request):
    from ..addons.mooduo_core import segmentos
    from .app import env_of, installed_modules, load_context

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    with env_of(ctx) as env:
        if "mooduo_whatsapp" not in installed_modules(env.conn) or "mooduo_whatsapp" in segmentos.desligados(
            env.conn, env.company_id
        ):
            raise HTTPException(404)
    return ctx


def _url(secao):
    return "/whatsapp-meta/" + secao


def _lista(cur, secao, cid, q, estado, offset):
    # Os mesmos predicados de empresa, busca e situação valem para a contagem e para a página.
    if secao == "modelos":
        sql = """SELECT id,tipo,nome_meta,idioma,status_meta,ativo FROM wa_modelo WHERE company_id=%s
                  AND strpos(lower(nome_meta || ' ' || tipo),lower(%s)) > 0
                  AND (%s='' OR status_meta=%s)"""
        parametros = (cid, q, estado, estado)
        ordem = "nome_meta,id"
    elif secao == "contas":
        sql = f"""SELECT * FROM (
                      SELECT {COL_CONTA}, 'rascunho' AS estado FROM wa_conta_rascunho WHERE company_id=%s
                      UNION ALL
                      SELECT c.id,'Conta principal (Configurações)',s.phone,s.waba,NULL,'principal'
                        FROM core_company c CROSS JOIN LATERAL (
                          SELECT max(value #>> '{{}}') FILTER (WHERE key='servicos.wa_phone_number_id') AS phone,
                                 max(value #>> '{{}}') FILTER (WHERE key='servicos.wa_waba_id') AS waba
                            FROM settings_value WHERE company_id=c.id AND deleted_at IS NULL
                        ) s WHERE c.id=%s AND coalesce(s.phone,'')<>''
                  ) a WHERE strpos(lower(concat_ws(' ',nome,phone_number_id,waba_id,app_id)),lower(%s))>0
                        AND (%s='' OR estado=%s)"""
        parametros = (cid, cid, q, estado, estado)
        ordem = "estado,nome,id"
    else:
        sql = """SELECT * FROM (
                   SELECT id, 'saida' AS direcao, destino, criada_em AS data,
                          coalesce(entrega_estado,estado) AS estado FROM svc_notificacao
                    WHERE company_id=%s AND canal='whatsapp' AND coalesce(wa_mensagem_id,'') NOT LIKE 'teste-%%'
                   UNION ALL
                   SELECT id, 'entrada', coalesce(bruto->'item'->>'from', bruto->>'from'), recebido_em, 'recebida'
                    FROM wa_evento_entrada WHERE company_id=%s AND tipo='mensagem'
                 ) m WHERE strpos(lower(concat_ws(' ',destino,direcao,estado)),lower(%s))>0
                       AND (%s='' OR estado=%s)"""
        parametros = (cid, cid, q, estado, estado)
        ordem = "data DESC NULLS LAST,direcao,id"
    total = cur.execute(f"SELECT count(*) AS n FROM ({sql}) filtrado", parametros).fetchone()["n"]
    offset = min(max(0, offset) // WA_PAGINA, max(0, total - 1) // WA_PAGINA) * WA_PAGINA
    if not total:
        return [], offset, total
    registros = cur.execute(f"{sql} ORDER BY {ordem} LIMIT %s OFFSET %s",
                            (*parametros, WA_PAGINA, offset)).fetchall()
    return registros, offset, total


@router.get("")
def whatsapp_meta(request: Request):
    _ctx(request)
    return RedirectResponse(_url("modelos"), 303)


@router.get("/{secao}")
def lista(request: Request, secao: str, q: str = "", estado: str = "", pagina: int = 1, offset: int | None = None):
    from .app import env_of, render

    if secao not in SECOES:
        raise HTTPException(404)
    ctx = _ctx(request)
    q = q.strip()[:120]
    estados = META if secao == "modelos" else ENTREGAS if secao == "mensagens" else {
        "principal": "Principal", "rascunho": "Rascunho"}
    estado = estado if estado in estados else ""
    if offset is None:
        offset = WA_PAGINA * (max(1, min(10000, pagina)) - 1)
    base = _url(secao)

    def estado_url(novo):
        parametros = {k: v for k, v in (("q", q), ("estado", novo)) if v}
        return base + ("?" + urlencode(parametros) if parametros else "")

    facetas = []
    if q:
        facetas.append({"label": q, "kind": "text", "remove": base + ("?" + urlencode({"estado": estado}) if estado else "")})
    if estado:
        facetas.append({"label": f"Situação: {estados[estado]}", "kind": "filter", "remove": estado_url("")})
    with env_of(ctx) as env, env.conn.cursor(row_factory=dict_row) as cur:
        registros, offset, total = _lista(cur, secao, env.company_id, q, estado, offset)
    resposta = render(request, "whatsapp_meta.html", ctx, secao=secao, titulo=SECOES[secao], base=base,
                      registros=registros, q=q, estado=estado, estados=estados, facetas=facetas,
                      estado_url=estado_url, offset=offset, total=total, limite=WA_PAGINA)
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


def _registro(cur, secao, cid, rid, direcao=""):
    if secao == "modelos":
        return cur.execute(f"SELECT {COL_MODELO} FROM wa_modelo WHERE company_id=%s AND id=%s",
                           (cid, rid)).fetchone()
    if secao == "contas":
        if cid == rid:
            rows = _lista(cur, "contas", cid, "", "principal", 1)
            return rows[0] if rows else None
        return cur.execute(f"SELECT {COL_CONTA}, criado_em, atualizado_em, 'rascunho' AS estado FROM wa_conta_rascunho WHERE company_id=%s AND id=%s",
                           (cid, rid)).fetchone()
    if direcao == "saida":
        return cur.execute("""SELECT id, destino, criada_em AS data, texto, coalesce(entrega_estado,estado) AS estado,
                                     entrega_em FROM svc_notificacao WHERE company_id=%s AND id=%s AND canal='whatsapp'
                                     AND coalesce(wa_mensagem_id,'') NOT LIKE 'teste-%%'""", (cid, rid)).fetchone()
    if direcao == "entrada":
        return cur.execute("""SELECT id, coalesce(bruto->'item'->>'from', bruto->>'from') AS destino, recebido_em AS data, 'recebida' AS estado,
                                     coalesce(bruto->'item'->'text'->>'body', bruto->'text'->>'body') AS texto, NULL AS entrega_em
                                FROM wa_evento_entrada WHERE company_id=%s AND id=%s AND tipo='mensagem'""",
                           (cid, rid)).fetchone()
    return None


def _form(request, ctx, secao, rid, dados, erro=None, status_code=200):
    from .app import render

    resposta = render(request, "whatsapp_meta_form.html", ctx, secao=secao, titulo=SECOES[secao],
                      base=_url(secao), rid=rid, dado=dados, erro=erro, estados=META if secao == "modelos" else ENTREGAS)
    resposta.status_code = status_code
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


@router.get("/{secao}/novo")
def novo(request: Request, secao: str):
    if secao not in ("modelos", "contas"):
        raise HTTPException(404)
    return _form(request, _ctx(request), secao, None, {"idioma": "pt_BR", "status_meta": "PENDENTE", "parametros": ["texto"]})


@router.get("/{secao}/{rid}")
def ficha(request: Request, secao: str, rid: UUID, direcao: str = ""):
    from .app import env_of

    if secao not in SECOES:
        raise HTTPException(404)
    ctx = _ctx(request)
    with env_of(ctx) as env, env.conn.cursor(row_factory=dict_row) as cur:
        dado = _registro(cur, secao, env.company_id, rid, direcao)
    if dado is None:
        raise HTTPException(404)
    return _form(request, ctx, secao, rid, dado)


def _validar(form, secao):
    if secao == "contas":
        dado = {k: str(form.get(k, "")).strip() for k in ("nome", "phone_number_id", "waba_id", "app_id")}
        ids = (dado["phone_number_id"], dado["waba_id"], dado["app_id"])
        erro = None if 0 < len(dado["nome"]) <= 100 and all(
            n.isascii() and n.isdigit() and len(n) <= 40 for n in ids) else "Informe o nome e os três IDs numéricos da Meta."
        return dado, erro
    dado = {k: str(form.get(k, "")).strip() for k in ("tipo", "nome_meta", "idioma", "corpo")}
    for k in ("botoes", "parametros"):
        dado[k] = [p.strip() for p in str(form.get(k, "")).splitlines() if p.strip()]
    erro = None
    if not all(0 < len(dado[k]) <= n for k, n in (("tipo", 80), ("nome_meta", 100), ("idioma", 15))):
        erro = "Informe o nome na Meta, o idioma e o tipo de aviso."
    elif len(dado["corpo"]) > 2048 or len(dado["botoes"]) > 10 or len(dado["parametros"]) > 20 or any(
        len(p) > 100 for p in dado["botoes"] + dado["parametros"]
    ):
        erro = "O corpo, os botões ou as variáveis excedem o limite deste cadastro."
    return dado, erro


async def _salvar(request, secao, rid):
    from .app import env_of

    if secao not in ("modelos", "contas"):
        raise HTTPException(404)
    ctx = _ctx(request)
    dado, erro = _validar(await request.form(), secao)
    try:
        with env_of(ctx) as env, env.conn.cursor(row_factory=dict_row) as cur:
            cid = env.company_id
            atual = _registro(cur, secao, cid, rid) if rid else None
            if rid and not atual:
                raise HTTPException(404)
            if atual and atual.get("estado") == "principal":
                raise HTTPException(403, "Edite a conta principal nas configurações existentes.")
            if atual and secao == "contas":
                dado.update(criado_em=atual["criado_em"], atualizado_em=atual["atualizado_em"])
            dado["status_meta"] = atual["status_meta"] if atual and secao == "modelos" else "PENDENTE"
            dado["ativo"] = atual["ativo"] if atual and secao == "modelos" else False
            if secao == "contas" and not erro:
                principal = _registro(cur, "contas", cid, cid)
                if principal and principal["phone_number_id"] == dado["phone_number_id"]:
                    erro = "Esse número já pertence à conta principal."
            if not erro:
                novo_id = rid or uuid7()
                if secao == "contas":
                    valores = tuple(dado[k] for k in ("nome", "phone_number_id", "waba_id", "app_id"))
                    if rid:
                        cur.execute("""UPDATE wa_conta_rascunho SET nome=%s,phone_number_id=%s,waba_id=%s,
                                       app_id=%s,atualizado_em=now() WHERE company_id=%s AND id=%s""",
                                    (*valores, cid, rid))
                    else:
                        cur.execute("""INSERT INTO wa_conta_rascunho (nome,phone_number_id,waba_id,app_id,company_id,id)
                                       VALUES (%s,%s,%s,%s,%s,%s)""", (*valores, cid, novo_id))
                else:
                    valores = (dado["tipo"], dado["nome_meta"], dado["idioma"], Jsonb(dado["parametros"]),
                               dado["corpo"], Jsonb(dado["botoes"]))
                    if rid:
                        # A regra usa nome/idioma aprovado; só webhook muda aprovação.
                        if (atual["ativo"] or atual["status_meta"] == "APPROVED") and any(
                            dado[k] != atual[k] for k in ("tipo", "nome_meta", "idioma", "parametros")
                        ):
                            erro = "A regra e as variáveis de um modelo ativo ou aprovado não podem ser alteradas aqui."
                        else:
                            cur.execute("""UPDATE wa_modelo SET tipo=%s,nome_meta=%s,idioma=%s,parametros=%s,
                                           corpo=%s,botoes=%s,atualizado_em=now() WHERE company_id=%s AND id=%s""",
                                        (*valores, cid, rid))
                    else:
                        cur.execute("""INSERT INTO wa_modelo (tipo,nome_meta,idioma,parametros,corpo,botoes,company_id,id,ativo)
                                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,false)""", (*valores, cid, novo_id))
    except UniqueViolation:
        erro = "Já existe registro da empresa com esse tipo de aviso ou ID de telefone."
    if erro:
        return _form(request, ctx, secao, rid, dado, erro=erro, status_code=422)
    return RedirectResponse(f"{_url(secao)}/{novo_id}", 303)


@router.post("/{secao}/novo")
async def salvar_novo(request: Request, secao: str):
    return await _salvar(request, secao, None)


@router.post("/{secao}/{rid}")
async def salvar_edicao(request: Request, secao: str, rid: UUID):
    return await _salvar(request, secao, rid)


