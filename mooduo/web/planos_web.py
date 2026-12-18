"""App Planos (base central, ``mooduo_planos``): lista e ficha de planos e de versões, e as ações Publicar, Nova versão
e Encerrar.

Usa as telas genéricas (``records``: lista com busca, Novo, arquivar) com as views do módulo. O roteador entra
pelo próprio módulo (``modulo_app.ligar``), sem editar ``app.py``. As regras (versão publicada não muda, vigência
sem sobreposição) estão no módulo e no banco, não aqui.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_planos import servico as PS
from ..addons.mooduo_planos.models import ESTADOS_VERSAO, PlanoErro
from ..orm import AccessError, Filter
from .app import env_of, friendly_error, load_context, toast
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE_PLANOS = "/planos"
BASE_VERSOES = "/planos/versoes"


def _mensagem(exc: Exception) -> str:
    if isinstance(exc, (PlanoErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def botoes_plano(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"{BASE_PLANOS}/{rec.id}"
    return [{"url": base + "/nova-versao", "label": "Nova versão", "primary": True,
             "confirm": "A versão nova nasce em rascunho, com os preços, limites, módulos e campos fiscais da última "
                        "versão. Nada muda no que já está publicado.",
             "confirm_title": "Criar uma versão nova?"},
            {"url": base + "/versoes", "label": "Ver versões", "method": "get"}]


def botoes_versao(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"{BASE_VERSOES}/{rec.id}"
    out: list[dict] = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/publicar", "label": "Publicar", "primary": True,
                    "confirm": "Depois de publicada, preço, limites, módulos e campos fiscais não mudam: "
                               "mudar será publicar uma versão nova.",
                    "confirm_title": "Publicar esta versão?"})
    out.append({"url": base + "/nova-versao", "label": "Nova versão",
                "confirm": "A versão nova nasce em rascunho, copiada desta.", "confirm_title": "Criar uma versão nova?"})
    if rec.estado == "publicada":
        out.append({"url": base + "/encerrar", "label": "Encerrar",
                    "confirm": "A versão fica válida até hoje e deixa de ser vendida a partir de amanhã. As "
                               "assinaturas que já existem continuam nela.",
                    "confirm_title": "Encerrar esta versão?"})
    return out


def _versoes_do_plano(request: Request, env):
    """``?plano=<id>``: a lista de versões mostra só as do plano (botão Ver versões da ficha do plano)."""
    plano = request.query_params.get("plano") or ""
    try:
        return Filter.eq("plano_id", uuid.UUID(plano)) if plano else Filter.TRUE
    except ValueError:
        return Filter.TRUE


def _cfg(base, title, one, plural, new_label, *, female=False, empty_text="", **extra):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text, female=female)
    cfg["app"] = "planos"
    cfg["archive_one"] = "some das buscas; as versões e o que já foi publicado continuam iguais."
    cfg["archive_many"] = "Os planos selecionados somem das buscas; o que já foi publicado continua igual."
    cfg.update(extra)
    return cfg


CONFIG.update({
    "pln.plano": _cfg(BASE_PLANOS, "Planos", "plano", "planos", "Novo plano", flow_buttons=botoes_plano,
                      empty_text="Cadastre o plano com um código estável (ex.: essencial). Preços, limites e módulos "
                                 "ficam na versão: use Nova versão na ficha do plano."),
    "pln.versao": _cfg(BASE_VERSOES, "Versões dos planos", "versão", "versões", "Nova versão", female=True,
                       no_archive=True, flow_buttons=botoes_versao, stages=list(ESTADOS_VERSAO),
                       extra_domain=_versoes_do_plano,
                       empty_text="Crie a versão pela ficha do plano (Nova versão). Publicada, ela não muda mais."),
})


def _rotas_de(model: str, base: str, *, arquivar: bool = True) -> None:
    """As mesmas rotas de cadastro do ``records`` (lista, novo, criar, abrir, salvar e arquivar), neste roteador."""

    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def arquivar_um(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    if arquivar:
        router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
        router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar_um, methods=["POST"])


# Versões antes dos planos: ``/planos/versoes`` não pode cair na rota ``/planos/{rid}`` (que só aceita UUID, mas a
# ordem deixa isso explícito).
_rotas_de("pln.versao", BASE_VERSOES, arquivar=False)
_rotas_de("pln.plano", BASE_PLANOS)


@router.get(BASE_PLANOS + "/{rid:uuid}/versoes")
def versoes_do_plano(rid: uuid.UUID):
    return RedirectResponse(f"{BASE_VERSOES}?plano={rid}", status_code=303)


def _acao(request: Request, model: str, rid: uuid.UUID, fazer, sucesso: str, volta: str):
    """Roda a ação na transação da tela; erro de regra vira aviso na própria ficha."""
    ctx = load_context(request)
    destino = volta
    try:
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                raise PlanoErro("Registro não encontrado nesta empresa.")
            novo = fazer(env, rec)
            if novo is not None:
                destino = f"{BASE_VERSOES}/{novo.id}"
    except Exception as exc:  # noqa: BLE001 — a mensagem vai para a pessoa; a transação já voltou
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", sucesso)
    return RedirectResponse(destino, status_code=303)


@router.post(BASE_VERSOES + "/{rid:uuid}/publicar")
def publicar(request: Request, rid: uuid.UUID):
    return _acao(request, "pln.versao", rid, lambda env, v: PS.publicar(env, v),
                 "Versão publicada. A partir de agora ela não muda: para mudar, crie uma versão nova.",
                 f"{BASE_VERSOES}/{rid}")


@router.post(BASE_VERSOES + "/{rid:uuid}/encerrar")
def encerrar(request: Request, rid: uuid.UUID):
    return _acao(request, "pln.versao", rid, lambda env, v: PS.encerrar(env, v),
                 "Versão encerrada: válida até hoje, deixa de ser vendida a partir de amanhã.", f"{BASE_VERSOES}/{rid}")


@router.post(BASE_VERSOES + "/{rid:uuid}/nova-versao")
def nova_versao_da_versao(request: Request, rid: uuid.UUID):
    def fazer(env, v):
        plano = env["pln.plano"].browse([v.plano_id])
        return PS.nova_versao(env, plano, origem=v)

    return _acao(request, "pln.versao", rid, fazer, "Versão nova criada em rascunho.", f"{BASE_VERSOES}/{rid}")


@router.post(BASE_PLANOS + "/{rid:uuid}/nova-versao")
def nova_versao_do_plano(request: Request, rid: uuid.UUID):
    return _acao(request, "pln.plano", rid, lambda env, p: PS.nova_versao(env, p),
                 "Versão nova criada em rascunho.", f"{BASE_PLANOS}/{rid}")


APP = {"key": "planos", "name": "Planos", "href": BASE_PLANOS, "module": "mooduo_planos",
       "prefixes": ("/planos",), "custom": True, "icon": "layers", "color": "#0B6B57",
       "menus": [("Planos", BASE_PLANOS), ("Versões", BASE_VERSOES)]}


def ligar() -> None:
    from .modulo_app import ligar as _ligar

    _ligar("mooduo_planos", router, APP)


ligar()
