"""Fluxos públicos e administrativos de avaliações."""
from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .. import db
from ..addons.mooduo_ecommerce import avaliacoes as R, conta, servico as S
from ..addons.mooduo_website.servico import achar_endereco, resolver_publico
from .ecommerce_web import _base, _no_cache, _site, _subsessao, _web, contexto_admin, render_loja

router = APIRouter(prefix="/site/ecommerce/avaliacoes")


def foto_response(corpo):
    if corpo is None:
        raise HTTPException(404)
    return Response(corpo, media_type="image/jpeg",
                    headers={"Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff"})


async def enviar_publica(request, chave, pid):
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
        raise HTTPException(415)
    with db.init_pool().connection() as conn:
        achou = achar_endereco(conn,chave)
    if not achou:
        raise HTTPException(404)
    with db.pooled_env(user_id=None,company_id=achou[0],company_ids=[achou[0]]) as env:
        site = env["site.site"].browse([achou[1]])
        if not site or not site.no_ar or not S.instalada(env) or not resolver_publico(env,site,"/"):
            raise HTTPException(404)
        sessao = _subsessao(request,site,criar=False)
        cliente = conta.cliente_atual(env, site, sessao.get("cliente_token"))
        if not cliente:
            raise HTTPException(403, "Entre na sua conta para avaliar.")

        async def limitado():
            tamanho = 0
            async for parte in request.stream():
                tamanho += len(parte)
                if tamanho > R.MAX_FOTO + 20 * 1024:
                    raise MultiPartException("Envie uma foto de até 2 MB.")
                yield parte

        parser = MultiPartParser(request.headers, limitado(), max_files=1, max_fields=3, max_part_size=8192)
        try:
            formulario = await parser.parse()
        except MultiPartException as exc:
            raise HTTPException(413, "Formulário inválido ou muito grande.") from exc
        try:
            csrf = formulario.get("loja_token", "")
            if not isinstance(csrf,str) or not csrf or not hmac.compare_digest(sessao["token"].encode(),csrf.encode()):
                raise HTTPException(403, "Atualize a página da loja e tente novamente.")
            nota = formulario.get("nota")
            comentario = formulario.get("comentario", "")
            arquivo = formulario.get("foto")
            try:
                if not isinstance(nota,str) or nota not in {"1","2","3","4","5"} or not isinstance(comentario,str):
                    raise S.LojaErro("Selecione uma nota de 1 a 5.")
                imagem = await arquivo.read(R.MAX_FOTO+1) if isinstance(arquivo,UploadFile) and arquivo.filename else None
                await run_in_threadpool(R.enviar,env,site,cliente["id"],pid,int(nota),comentario,imagem)
            except S.LojaErro as exc:
                return render_loja(request,chave,env,site,S.LOJA+f"/produto/{pid}",erro=str(exc),codigo=422)
        finally:
            await formulario.close()
    return _no_cache(RedirectResponse(_base(request,chave)+f"/produto/{pid}#avaliacoes",status_code=303))


ROTULOS = {"pendente": "Pendentes", "publicada": "Publicadas", "oculta": "Ocultas"}
BASE = "/site/ecommerce/avaliacoes"


@router.get("")
def lista(request: Request, estado: str = "pendente", pagina: int = Query(1, ge=1, le=1000),
          q: str = Query("", max_length=120), view: str = "list"):
    from .app import url_with

    if estado not in {*R.ESTADOS, "todas"}:
        raise HTTPException(422)
    view = view if view in ("list", "kanban", "painel") else "list"
    ctx = contexto_admin(request)
    env_of, _, render, _ = _web()
    q = q.strip()
    with env_of(ctx) as env:
        site = _site(env)
        filtro = """ FROM ecommerce_avaliacao a JOIN core_produto p ON p.id=a.produto_id AND p.company_id=a.company_id
                    WHERE a.company_id=%s AND a.site_id=%s
                    AND strpos(lower(p.nome || ' ' || coalesce(a.comentario,'')),lower(%s))>0 """
        params = (env.company_id, site.id, q)
        dados = dict(env.conn.execute("SELECT a.estado,count(*)" + filtro + " GROUP BY a.estado", params))
        total = sum(dados.values()) if estado == "todas" else dados.get(estado, 0)
        recorte = "" if estado == "todas" else " AND a.estado=%s"
        args = params if estado == "todas" else (*params, estado)
        rows = S._rows(env, "SELECT a.id,a.nota,a.comentario,a.estado,p.nome produto" + filtro + recorte
                       + " ORDER BY a.criado_em DESC,a.id DESC LIMIT 30 OFFSET %s",
                       (*args, (pagina-1)*30)) if view != "painel" else []
    cards = [{"label": "Avaliações", "valor": sum(dados.values()),
              "href": url_with(request, view="list", estado="todas", pagina=None)}]
    cards += [{"label": l, "valor": dados.get(e, 0),
               "href": url_with(request, view="list", estado=e, pagina=None)} for e, l in ROTULOS.items()]
    return render(request, "ecommerce_avaliacoes_admin.html", ctx, rows=rows, estado=estado,
                  pagina=pagina, mais=pagina*30 < total, q=q, view=view, cards=cards, rotulos=ROTULOS, base=BASE)


@router.get("/{rid:uuid}")
def ficha(request: Request, rid: uuid.UUID):
    ctx = contexto_admin(request)
    env_of, _, render, _ = _web()
    with env_of(ctx) as env:
        site = _site(env)
        rows = S._rows(env, """SELECT a.id,a.nota,a.comentario,a.estado,a.criado_em,p.nome produto,
                      (a.foto IS NOT NULL) tem_foto FROM ecommerce_avaliacao a
                      JOIN core_produto p ON p.id=a.produto_id AND p.company_id=a.company_id
                      WHERE a.company_id=%s AND a.site_id=%s AND a.id=%s""", (env.company_id, site.id, rid))
        if not rows:
            raise HTTPException(404)
    return render(request, "ecommerce_avaliacao_ficha.html", ctx, item=rows[0], rotulos=ROTULOS, base=BASE)


@router.get("/{rid:uuid}/foto")
def foto_admin(request: Request, rid: uuid.UUID):
    ctx = contexto_admin(request)
    env_of,_,_,_ = _web()
    with env_of(ctx) as env:
        return foto_response(R.foto(env,_site(env),rid,publica=False))


@router.post("/{rid:uuid}")
def moderar(request: Request, rid: uuid.UUID, decisao: str=Form(...)):
    ctx = contexto_admin(request)
    env_of,_,_,toast = _web()
    if decisao not in {"publicada","oculta"}:
        raise HTTPException(422)
    with env_of(ctx) as env:
        if not R.moderar(env,_site(env),rid,decisao):
            raise HTTPException(404)
    toast(request,"success","Moderação registrada.")
    return RedirectResponse(f"{BASE}/{rid}", status_code=303)
