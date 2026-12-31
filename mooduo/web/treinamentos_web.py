"""Rotas administrativas do Treinamentos. Nenhum endpoint público nesta fase."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse, Response

from ..addons.mooduo_treinamentos import acesso as A
from ..addons.mooduo_treinamentos import conteudo as C
from ..addons.mooduo_treinamentos import cursos as T
from ..orm import AccessError
from .app import env_of, load_context, toast
from .app import render as render_native

router = APIRouter()
BASE = T.BASE
OPCOES = dict(
    niveis=C.NIVEIS,
    modalidades=C.MODALIDADES,
    visibilidades=C.VISIBILIDADES,
    inscricoes=C.INSCRICOES,
    conclusoes=C.CONCLUSOES,
    tipos=C.TIPOS,
    estados=T.ESTADOS,
)


def _ctx(request):
    # Estas ações usam sessão + CSRF. Um cabeçalho Bearer arbitrário não as isenta do token.
    if request.headers.get("authorization", "").lower().startswith("bearer "):
        raise HTTPException(403, "Neste módulo, use a sessão autenticada do Mooduo.")
    return load_context(request)


def render(request, name, ctx, **kwargs):
    resp = render_native(request, name, ctx, **kwargs)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def _erro(exc):
    if isinstance(exc, AccessError):
        raise HTTPException(403, str(exc)) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(404, str(exc)) from exc
    raise HTTPException(422, str(exc)) from exc


def _leitura(ctx, fn):
    try:
        with env_of(ctx) as env:
            return fn(env)
    except (AccessError, LookupError, C.Erro) as exc:
        _erro(exc)


def _redir(url):
    return RedirectResponse(url, status_code=303)


def _url(cid, vid=None):
    return f"{BASE}/{cid}" + (f"?versao={vid}" if vid else "")


async def _form(request):
    # A leitura do arquivo fica limitada, antes de qualquer modificação de banco.
    try:
        tamanho = int(request.headers.get("content-length", "0"))
    except ValueError as exc:
        raise C.Erro("Tamanho do envio inválido.") from exc
    if tamanho > C.MAX_ARQUIVO + 256 * 1024:
        raise C.Erro("Envio muito grande. Escolha um arquivo de até 5 MB.")
    async with request.form(max_files=1, max_fields=60, max_part_size=160 * 1024) as f:
        data = {k: v for k, v in f.items() if isinstance(v, str)}
        data["requisitos"] = f.getlist("requisitos")
        upload = f.get("arquivo") or f.get("capa")
        dados = await upload.read(C.MAX_ARQUIVO + 1) if hasattr(upload, "read") and upload.filename else None
        if dados and len(dados) > C.MAX_ARQUIVO:
            raise C.Erro("Escolha um arquivo de até 5 MB.")
        return data, dados


def _escrever(request, ctx, fn, volta, sucesso):
    try:
        with env_of(ctx) as env:
            res = fn(env)
        toast(request, "success", sucesso)
        return _redir(volta(res) if callable(volta) else volta)
    except (AccessError, LookupError) as exc:
        _erro(exc)
    except C.Erro as exc:
        toast(request, "error", str(exc))
        return _redir(volta(None) if callable(volta) else volta)


@router.get("/treinamentos")
def inicio(request: Request):
    ctx = _ctx(request)
    _leitura(ctx, A.papel)
    return _redir(BASE)


@router.get(BASE)
def cursos(request: Request, q: str = "", f: str = "", view: str = "list", page: int = 1):
    ctx = _ctx(request)
    mobile = request.cookies.get("o_cel") == "1"
    view = "kanban" if mobile else view if view in ("list", "kanban", "painel") else "list"
    rows, total, contagens = _leitura(ctx, lambda env: T.listar(env, q, f, page))
    return render(
        request,
        "treinamentos_lista.html",
        ctx,
        cursos=rows,
        total=total,
        contagens=contagens,
        q=q,
        f=f,
        view=view,
        page=page,
        mobile=mobile,
        **OPCOES,
    )


def _form_curso(request, ctx, cid=None, vid=None, values=None, erro=None):
    def carregar(env):
        role = A.papel(env)
        d = T.detalhe(env, cid, vid) if cid else None
        if d and not d["editavel"]:
            raise C.Erro("Este curso ou versão não pode ser editado.")
        opcoes = T.opcoes_requisitos(env, cid)
        if d:
            conhecidos = {r["id"] for r in opcoes}
            opcoes.extend(
                {"id": r["requisito_id"], "titulo": r["titulo"]}
                for r in d["requisitos"]
                if r["requisito_id"] not in conhecidos
            )
        return role, d, opcoes, T.responsaveis(env)

    role, d, opcoes, usuarios = _leitura(ctx, carregar)
    if values is None:
        values = (
            {
                **d["versao"],
                "tags": ", ".join(d["versao"]["tags"]),
                "nota_min": int(d["versao"]["nota_min"]),
                "responsavel_id": str(d["curso"]["responsavel_id"]),
                "requisitos": [str(r["requisito_id"]) for r in d["requisitos"]],
            }
            if d
            else {}
        )
    resp = render(
        request,
        "treinamentos_curso_form.html",
        ctx,
        d=d,
        values=values,
        erro=erro,
        role=role,
        prerequisitos=opcoes,
        usuarios=usuarios,
        **OPCOES,
    )
    if erro:
        resp.status_code = 422
    return resp


@router.get(BASE + "/novo")
def novo(request: Request):
    return _form_curso(request, _ctx(request))


@router.post(BASE + "/novo")
async def criar(request: Request):
    ctx = _ctx(request)
    data = {}
    try:
        _leitura(ctx, A.papel)
        data, capa = await _form(request)
        with env_of(ctx) as env:
            cid = T.criar(env, data, capa, data["requisitos"])
        toast(request, "success", "Curso criado.")
        return _redir(_url(cid))
    except C.Erro as exc:
        return _form_curso(request, ctx, values=data, erro=str(exc))
    except (AccessError, LookupError) as exc:
        _erro(exc)


@router.get(BASE + "/{cid}")
def curso(request: Request, cid: uuid.UUID, versao: uuid.UUID | None = None):
    ctx = _ctx(request)
    d = _leitura(ctx, lambda env: T.detalhe(env, cid, versao))
    return render(request, "treinamentos_curso.html", ctx, d=d, **OPCOES)


@router.get(BASE + "/{cid}/versoes/{vid}/editar")
def editar_curso(request: Request, cid: uuid.UUID, vid: uuid.UUID):
    return _form_curso(request, _ctx(request), cid, vid)


@router.post(BASE + "/{cid}/versoes/{vid}/editar")
async def salvar_curso(request: Request, cid: uuid.UUID, vid: uuid.UUID):
    ctx = _ctx(request)
    data = {}
    try:
        _leitura(ctx, A.papel)
        data, capa = await _form(request)
        with env_of(ctx) as env:
            T.editar(env, cid, vid, data.get("revisao"), data, capa, data["requisitos"])
        toast(request, "success", "Curso atualizado.")
        return _redir(_url(cid, vid))
    except C.Erro as exc:
        return _form_curso(request, ctx, cid, vid, values=data, erro=str(exc))
    except (AccessError, LookupError) as exc:
        _erro(exc)


@router.post(BASE + "/{cid}/publicar/{vid}")
async def publicar(request: Request, cid: uuid.UUID, vid: uuid.UUID):
    ctx = _ctx(request)
    data, _ = await _form(request)
    return _escrever(
        request, ctx, lambda env: T.publicar(env, cid, vid, data.get("revisao")), _url(cid, vid), "Versão publicada."
    )


@router.post(BASE + "/{cid}/nova-versao")
def nova_versao(request: Request, cid: uuid.UUID):
    ctx = _ctx(request)
    return _escrever(
        request, ctx, lambda env: T.nova_versao(env, cid), lambda vid: _url(cid, vid), "Novo rascunho criado."
    )


@router.post(BASE + "/{cid}/duplicar/{vid}")
def duplicar(request: Request, cid: uuid.UUID, vid: uuid.UUID):
    ctx = _ctx(request)
    return _escrever(
        request,
        ctx,
        lambda env: T.duplicar(env, cid, vid),
        lambda novo: _url(novo) if novo else _url(cid, vid),
        "Curso duplicado como rascunho.",
    )


@router.post(BASE + "/{cid}/arquivar")
def arquivar(request: Request, cid: uuid.UUID):
    ctx = _ctx(request)
    return _escrever(request, ctx, lambda env: T.arquivar(env, cid), _url(cid), "Curso arquivado.")


def _form_conteudo(request, ctx, cid, vid, tipo, rid=None, values=None, erro=None):
    d = _leitura(ctx, lambda env: T.detalhe(env, cid, vid))
    if not d["editavel"]:
        raise HTTPException(422, "Crie uma nova versão para editar o conteúdo publicado.")
    secoes = d["secoes"]
    if rid:
        itens = secoes if tipo == "secao" else [l for s in secoes for l in s["licoes"]]
        item = next((r for r in itens if r["id"] == rid), None)
        if not item:
            raise HTTPException(404, "Conteúdo não encontrado nesta versão.")
    else:
        item = None
    if tipo == "licao" and not secoes:
        toast(request, "error", "Crie uma seção antes de cadastrar uma lição.")
        return _redir(_url(cid, vid))
    if values is None:
        values = item or {
            "secao_id": request.query_params.get("secao", ""),
            "ordem": 10,
            "obrigatoria": True,
            "tipo": "artigo",
        }
    resp = render(
        request, "treinamentos_conteudo_form.html", ctx, d=d, item=item, values=values, editor=tipo, erro=erro, **OPCOES
    )
    if erro:
        resp.status_code = 422
    return resp


@router.get(BASE + "/{cid}/versoes/{vid}/{editor}/novo")
def conteudo_novo(request: Request, cid: uuid.UUID, vid: uuid.UUID, editor: str):
    if editor not in ("secao", "licao"):
        raise HTTPException(404, "Conteúdo não encontrado.")
    return _form_conteudo(request, _ctx(request), cid, vid, editor)


@router.get(BASE + "/{cid}/versoes/{vid}/{editor}/{rid}/editar")
def conteudo_editar(request: Request, cid: uuid.UUID, vid: uuid.UUID, editor: str, rid: uuid.UUID):
    if editor not in ("secao", "licao"):
        raise HTTPException(404, "Conteúdo não encontrado.")
    return _form_conteudo(request, _ctx(request), cid, vid, editor, rid)


async def _salvar_conteudo(request, cid, vid, editor, rid=None):
    if editor not in ("secao", "licao"):
        raise HTTPException(404, "Conteúdo não encontrado.")
    ctx = _ctx(request)
    data = {}
    try:
        _leitura(ctx, A.papel)
        data, upload = await _form(request)
        with env_of(ctx) as env:
            if editor == "secao":
                T.salvar_secao(env, cid, vid, data.get("revisao"), data, rid)
            else:
                T.salvar_licao(env, cid, vid, data.get("revisao"), data, upload, rid)
        toast(request, "success", "Conteúdo salvo.")
        return _redir(_url(cid, vid))
    except C.Erro as exc:
        return _form_conteudo(request, ctx, cid, vid, editor, rid, data, str(exc))
    except (AccessError, LookupError) as exc:
        _erro(exc)


@router.post(BASE + "/{cid}/versoes/{vid}/{editor}/novo")
async def conteudo_criar(request: Request, cid: uuid.UUID, vid: uuid.UUID, editor: str):
    return await _salvar_conteudo(request, cid, vid, editor)


@router.post(BASE + "/{cid}/versoes/{vid}/{editor}/{rid}/editar")
async def conteudo_salvar(request: Request, cid: uuid.UUID, vid: uuid.UUID, editor: str, rid: uuid.UUID):
    return await _salvar_conteudo(request, cid, vid, editor, rid)


@router.post(BASE + "/{cid}/versoes/{vid}/{editor}/{rid}/remover")
async def conteudo_remover(request: Request, cid: uuid.UUID, vid: uuid.UUID, editor: str, rid: uuid.UUID):
    ctx = _ctx(request)
    if editor not in ("secao", "licao"):
        raise HTTPException(404, "Conteúdo não encontrado.")
    data, _ = await _form(request)
    fn = T.remover_secao if editor == "secao" else T.remover_licao
    return _escrever(
        request, ctx, lambda env: fn(env, cid, vid, data.get("revisao"), rid), _url(cid, vid), "Conteúdo removido."
    )


@router.get(BASE + "/{cid}/versoes/{vid}/capa")
def capa(request: Request, cid: uuid.UUID, vid: uuid.UUID):
    ctx = _ctx(request)
    dados, mime = _leitura(ctx, lambda env: T.midia(env, cid, vid))
    return Response(
        dados, media_type=mime, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    )


@router.get(BASE + "/{cid}/versoes/{vid}/licao/{lid}/arquivo")
def arquivo(request: Request, cid: uuid.UUID, vid: uuid.UUID, lid: uuid.UUID):
    ctx = _ctx(request)
    dados, mime = _leitura(ctx, lambda env: T.midia(env, cid, vid, lid))
    extensao = {"image/jpeg": "jpg", "application/pdf": "pdf", "video/mp4": "mp4", "video/webm": "webm"}[mime]
    # Documento e vídeo ficam privados e são baixados; nunca HTML/SVG ativo.
    return Response(
        dados,
        media_type=mime,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'{"inline" if mime == "image/jpeg" else "attachment"}; filename="licao.{extensao}"',
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


API = "/api/treinamentos/cursos"


def _json(ctx, fn, status=200):
    try:
        with env_of(ctx) as env:
            res = fn(env)
        return JSONResponse(
            jsonable_encoder({"ok": True, "dados": res}),
            status_code=status,
            headers={"Cache-Control": "private, no-store"},
        )
    except (AccessError, LookupError, C.Erro) as exc:
        return JSONResponse(
            {"ok": False, "mensagem": str(exc)},
            status_code=403 if isinstance(exc, AccessError) else 404 if isinstance(exc, LookupError) else 422,
            headers={"Cache-Control": "private, no-store"},
        )


async def _json_body(request):
    # JSON para ações explicitamente enumeradas, nenhum modelo/SQL arbitrário.
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 160 * 1024:
            raise HTTPException(413, "Corpo da solicitação muito grande.")
    import json

    try:
        data = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, "JSON inválido.") from exc
    if not isinstance(data, dict):
        raise HTTPException(400, "Informe um objeto JSON.")
    req = data.get("requisitos", [])
    if not isinstance(req, list) or any(not isinstance(x, str) for x in req):
        raise HTTPException(422, "Pré-requisitos devem ser uma lista de identificadores.")
    return data


@router.get(API)
def api_listar(request: Request, q: str = "", f: str = "", page: int = 1):
    return _json(_ctx(request), lambda env: T.listar(env, q, f, page))


@router.get(API + "/{cid}")
def api_detalhe(request: Request, cid: uuid.UUID, versao: uuid.UUID | None = None):
    return _json(_ctx(request), lambda env: T.detalhe(env, cid, versao))


@router.post(API)
async def api_criar(request: Request):
    ctx = _ctx(request)
    data = await _json_body(request)
    return _json(ctx, lambda env: T.criar(env, data, requisitos=data.get("requisitos", [])), 201)


@router.post(API + "/{cid}/acoes/{acao}")
async def api_acao(request: Request, cid: uuid.UUID, acao: str):
    ctx = _ctx(request)
    data = await _json_body(request)
    vid, rev, rid = data.get("versao_id"), data.get("revisao"), data.get("id")
    acoes = {
        "editar": lambda env: T.editar(env, cid, vid, rev, data, requisitos=data.get("requisitos", [])),
        "publicar": lambda env: T.publicar(env, cid, vid, rev),
        "nova-versao": lambda env: T.nova_versao(env, cid),
        "duplicar": lambda env: T.duplicar(env, cid, vid),
        "arquivar": lambda env: T.arquivar(env, cid),
        "salvar-secao": lambda env: T.salvar_secao(env, cid, vid, rev, data, rid),
        "salvar-licao": lambda env: T.salvar_licao(env, cid, vid, rev, data, lid=rid),
        "remover-secao": lambda env: T.remover_secao(env, cid, vid, rev, rid),
        "remover-licao": lambda env: T.remover_licao(env, cid, vid, rev, rid),
    }
    if acao not in acoes:
        raise HTTPException(404, "Ação não encontrada.")
    if acao not in ("nova-versao", "duplicar", "arquivar") and not vid:
        raise HTTPException(422, "Informe a versão do curso.")
    return _json(ctx, acoes[acao])
