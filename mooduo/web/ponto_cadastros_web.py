"""Cadastros do ponto (jornadas e vínculos) nas telas nativas.

Só existe com o módulo ``mooduo_ponto`` instalado e ligado para a empresa. Usa o motor de ``records`` nas rotas próprias
do módulo. ``/x`` continua reservado aos cadastros do Studio. O painel usa os mesmos filtros da lista.
"""

from __future__ import annotations

from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from starlette.datastructures import UploadFile

from mooduo.addons.mooduo_ponto import foto_referencia as fotos
from mooduo.orm import AccessError, DomainError

from .app import env_of, load_context, render

from .records import CONFIG as _RECORDS_CONFIG  # noqa: E402
from .records import _admin_block, _admin_cfg, _routes, consulta_da_lista  # noqa: E402

router = APIRouter()

if "ponto.jornada" not in _RECORDS_CONFIG:
    _cfg_jornada = _admin_cfg(
        "/ponto/cadastros/jornadas", "Jornadas", "jornada", "jornadas", "Cadastrar jornada", female=True,
        empty_text="Cadastre a jornada de trabalho (carga diária e tolerâncias). Depois, vincule os funcionários.",
        archive_one="não pode mais ser usada em novos vínculos; os vínculos já existentes continuam iguais.",
        archive_many="As jornadas selecionadas não podem mais ser usadas em novos vínculos.")
    _cfg_jornada.update({"app": "ponto", "breadcrumb_root": ("Ponto", "/ponto"),
                        "painel_url": "/ponto/cadastros/jornadas/painel"})
    _RECORDS_CONFIG["ponto.jornada"] = _cfg_jornada

if "ponto.vinculo" not in _RECORDS_CONFIG:
    _cfg_vinculo = _admin_cfg(
        "/ponto/cadastros/vinculos", "Vínculos de ponto", "vínculo", "vínculos", "Cadastrar vínculo",
        empty_text="Vincule cada funcionário à jornada dele. Sem vínculo ativo, o funcionário não consegue bater o ponto.",
        archive_one="deixa de bater ponto nesta empresa a partir de agora; as marcações anteriores continuam guardadas.",
        archive_many="Os funcionários selecionados deixam de bater ponto nesta empresa; as marcações anteriores continuam guardadas.")
    _cfg_vinculo.update({"app": "ponto", "breadcrumb_root": ("Ponto", "/ponto"),
                         "painel_url": "/ponto/cadastros/vinculos/painel",
                         "flow_buttons": lambda rec: [{"method": "get", "label": "Fotos de referência",
                                                        "url": f"/ponto/cadastros/vinculos/{rec.id}/identificacao",
                                                        "spa": "off"}]})
    _RECORDS_CONFIG["ponto.vinculo"] = _cfg_vinculo


for _modelo in ("ponto.jornada", "ponto.vinculo"):
    _routes(_modelo, _RECORDS_CONFIG[_modelo]["base"], destino=router)


_PAINEL_CADASTROS = {
    "jornadas": (
        "ponto.jornada",
        (("Ativas", "ativos"), ("Arquivadas", "arquivados"),
         ("Mensalistas", "regime_mensalista"), ("Horistas", "regime_horista"),
         ("Flexíveis", "regime_flexivel"), ("Móveis", "regime_movel")),
    ),
    "vinculos": ("ponto.vinculo", (("Ativos", "ativos"), ("Arquivados", "arquivados"))),
}


def _lista_cadastro(base: str, *, filtro: str = "", busca: str = "", visao: str = "list") -> str:
    parametros = [("view", visao)]
    if busca:
        parametros.append(("q", busca))
    if filtro:
        parametros.append(("f", filtro))
    return f"{base}?{urlencode(parametros)}"


@router.get("/ponto/cadastros/{cadastro}/painel", response_class=Response)
def painel_cadastro(request: Request, cadastro: str, q: str = ""):
    spec = _PAINEL_CADASTROS.get(cadastro)
    if spec is None:
        raise HTTPException(404)
    modelo, categorias = spec
    ctx = load_context(request)
    cfg = _RECORDS_CONFIG[modelo]
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    busca = q.strip()[:150]
    base = cfg["base"]
    cards = []
    # Não conte filtros ad hoc invisíveis no painel; os links devem abrir o mesmo recorte.
    recorte = Request({**request.scope, "query_string": b""}, request.receive)
    with env_of(ctx) as env:
        for titulo, filtro in categorias:
            dom, _ = consulta_da_lista(recorte, env, modelo, busca, [filtro] if filtro else [])
            cards.append({"titulo": titulo, "valor": env[modelo].search_count(dom),
                          "url": _lista_cadastro(base, filtro=filtro, busca=busca)})
    return render(request, "ponto_cadastro_painel.html", ctx, titulo=cfg["title"],
                  rota=cfg["painel_url"], q=busca, cards=cards,
                  visoes={"list": _lista_cadastro(base, busca=busca), "kanban": _lista_cadastro(base, busca=busca,
                          visao="kanban"), "painel": cfg["painel_url"] + ("?" + urlencode({"q": busca}) if busca else "")})

_FOTO_BASE = "/ponto/cadastros/vinculos/{vinculo_id}/identificacao"
_SEM_CACHE = fotos.CABECALHOS_PRIVADOS


def _identificacao(request: Request, vinculo_id: UUID, *, erro: str = "", status: int = 200):
    ctx = load_context(request)
    bloqueio = _admin_block(request, ctx, _RECORDS_CONFIG["ponto.vinculo"])
    if bloqueio:
        return bloqueio
    with env_of(ctx) as env:
        try:
            tem = fotos.tem(env, vinculo_id)
            rec = env["ponto.vinculo"].browse([vinculo_id])
            if not rec:
                raise HTTPException(404)
            dados = rec._records[0]
            nome = rec.display_name
        except AccessError:
            raise HTTPException(403, headers=_SEM_CACHE) from None
        except DomainError:
            raise HTTPException(404, headers=_SEM_CACHE) from None
    resp = render(request, "ponto_identificacao.html", ctx, vinculo_id=vinculo_id,
                  funcionario=dados["parceiro_id"], nome_vinculo=nome, ativo=dados["ativo"], tem=tem, erro=erro)
    resp.headers.update(_SEM_CACHE)
    resp.status_code = status
    return resp


@router.get(_FOTO_BASE)
def foto_identificacao(request: Request, vinculo_id: UUID):
    return _identificacao(request, vinculo_id)


@router.get(_FOTO_BASE + "/foto")
def foto_privada(request: Request, vinculo_id: UUID):
    ctx = load_context(request)
    bloqueio = _admin_block(request, ctx, _RECORDS_CONFIG["ponto.vinculo"])
    if bloqueio:
        return bloqueio
    with env_of(ctx) as env:
        try:
            foto = fotos.ler(env, vinculo_id)
        except AccessError:
            raise HTTPException(403, headers=_SEM_CACHE) from None
        except DomainError:
            raise HTTPException(404, headers=_SEM_CACHE) from None
    if foto is None:
        raise HTTPException(404, headers=_SEM_CACHE)
    return Response(foto, media_type=fotos.MIME_NORMALIZADO, headers=_SEM_CACHE)


@router.post(_FOTO_BASE)
async def foto_alterar(request: Request, vinculo_id: UUID):
    ctx = load_context(request)
    bloqueio = _admin_block(request, ctx, _RECORDS_CONFIG["ponto.vinculo"])
    if bloqueio:
        return bloqueio
    try:
        tamanho = int(request.headers.get("content-length", ""))
    except ValueError:
        tamanho = -1
    if not 0 <= tamanho <= fotos.LIMITE_UPLOAD + 8192:
        return _identificacao(request, vinculo_id, erro="Envie uma foto de até 4 MiB.", status=413)
    try:
        async with request.form(max_files=1, max_fields=4, max_part_size=8192) as form:
            try:
                funcionario = UUID(str(form.get("funcionario", "")))
            except ValueError:
                raise DomainError("Abra novamente a identificação do funcionário.") from None
            acao = form.get("acao")
            arquivo = form.get("foto")
            if acao == "guardar" and isinstance(arquivo, UploadFile):
                dados = await arquivo.read(fotos.LIMITE_UPLOAD + 1)
                with env_of(ctx) as env:
                    fotos.guardar(env, vinculo_id, dados, arquivo.content_type or "", esperado=funcionario)
            elif acao == "remover" and arquivo is None:
                with env_of(ctx) as env:
                    fotos.remover(env, vinculo_id, esperado=funcionario)
            else:
                raise DomainError("Selecione uma foto ou escolha remover.")
    except AccessError:
        raise HTTPException(403, headers=_SEM_CACHE) from None
    except DomainError as exc:
        return _identificacao(request, vinculo_id, erro=str(exc), status=422)
    return RedirectResponse(_FOTO_BASE.format(vinculo_id=vinculo_id), status_code=303, headers=_SEM_CACHE)
