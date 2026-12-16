"""Telas do Site da Mooduo na base central. O roteador entra pelo módulo, sem editar app.py."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_institucional import servico as SV
from ..addons.mooduo_institucional.models import SiteErro
from ..orm import AccessError
from .app import env_of, friendly_error, load_context, toast
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()


def _msg(exc: Exception) -> str:
    if isinstance(exc, (SiteErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def _botoes_dados(rec):
    if not rec or not rec.id:
        return []
    return [{"url": f"/institucional/dados/{rec.id}/publicar", "label": "Publicar site", "primary": True,
             "confirm": "A publicação confere a razão social, o CNPJ, o encarregado, a política e os planos. "
                        "Se faltar algo, nada é gravado.",
             "confirm_title": "Publicar o site?"}]


def _botoes_doc(rec):
    if not rec or not rec.id or rec.publicado_em:
        return []
    return [{"url": f"/institucional/documentos/{rec.id}/publicar", "label": "Publicar documento", "primary": True,
             "confirm": "Depois de publicado, o texto não muda. Para alterar, crie outra versão.",
             "confirm_title": "Publicar este documento?"}]


def _botoes_pub(rec):
    if not rec or not rec.id or rec.vigente:
        return []
    return [{"url": f"/institucional/publicacoes/{rec.id}/reverter", "label": "Reverter", "primary": True,
             "confirm": "O site volta a mostrar esta publicação.",
             "confirm_title": "Reverter para esta publicação?"}]


def _avisos(rec):
    if not rec:
        return []
    try:
        texto = SV.aviso_republicar(rec.env)
    except Exception:  # noqa: BLE001 — a ficha abre mesmo sem a conferência
        return []
    return [{"titulo": "Republicar", "texto": texto}] if texto else []


def _cfg(base, titulo, um, varios, novo, **extra):
    cfg = _aux(base, titulo, um, varios, novo)
    cfg["app"] = "institucional"
    cfg.update(extra)
    return cfg


CONFIG.update({
    "inst.dados": _cfg("/institucional/dados", "Dados públicos", "dados públicos", "dados públicos", "Novo",
                       flow_buttons=_botoes_dados, flow_avisos=_avisos,
                       empty_text="Cadastre o WhatsApp, o e-mail e o encarregado. A razão social e o CNPJ vêm da empresa."),
    "inst.ramo": _cfg("/institucional/ramos", "Ramos do site", "ramo", "ramos", "Novo ramo",
                      empty_text="O rótulo comercial e as três linhas do que já vem com o ramo."),
    "inst.documento": _cfg("/institucional/documentos", "Documentos legais", "documento", "documentos", "Novo documento",
                           flow_buttons=_botoes_doc,
                           empty_text="Política de privacidade e termos. Publicado, o texto não muda."),
    "inst.rodape": _cfg("/institucional/rodape", "Rodapé", "rodapé", "rodapés", "Novo",
                        empty_text="Texto legal e links extras. Contato e encarregado vêm dos dados públicos."),
    "inst.publicacao": _cfg("/institucional/publicacoes", "Publicações", "publicação", "publicações", "",
                            female=True, no_new=True, no_archive=True, flow_buttons=_botoes_pub,
                            empty_text="Nenhuma publicação ainda. Use Publicar site em Dados públicos."),
})


def _rotas(model: str, base: str, *, criar: bool = True) -> None:
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    if criar:
        async def novo(request: Request):
            return form_new(request, model)

        async def gravar(request: Request):
            return await form_create(request, model)

        async def arquivar_lote(request: Request):
            form = await request.form()
            return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

        async def arquivar_um(request: Request, rid: uuid.UUID):
            return bulk_archive(request, model, [str(rid)], base)

        router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base, gravar, methods=["POST"])
        router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
        router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar_um, methods=["POST"])


_rotas("inst.publicacao", "/institucional/publicacoes", criar=False)
_rotas("inst.dados", "/institucional/dados")
_rotas("inst.ramo", "/institucional/ramos")
_rotas("inst.documento", "/institucional/documentos")
_rotas("inst.rodape", "/institucional/rodape")


def _acao(request, model, rid, fazer, ok, volta):
    try:
        with env_of(load_context(request)) as env:
            rec = env[model].browse([rid])
            if not rec:
                raise SiteErro("Registro não encontrado nesta empresa.")
            fazer(env, rec)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _msg(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


@router.post("/institucional/dados/{rid:uuid}/publicar")
def publicar_site(request: Request, rid: uuid.UUID):
    return _acao(request, "inst.dados", rid, lambda env, _rec: SV.publicar(env),
                 "Site publicado.", f"/institucional/dados/{rid}")


@router.post("/institucional/documentos/{rid:uuid}/publicar")
def publicar_documento(request: Request, rid: uuid.UUID):
    return _acao(request, "inst.documento", rid, lambda env, doc: SV.publicar_documento(env, doc),
                 "Documento publicado. O texto não muda mais.", f"/institucional/documentos/{rid}")


@router.post("/institucional/publicacoes/{rid:uuid}/reverter")
def reverter(request: Request, rid: uuid.UUID):
    return _acao(request, "inst.publicacao", rid, lambda env, pub: SV.reverter(env, pub),
                 "Site revertido para esta publicação.", f"/institucional/publicacoes/{rid}")


APP = {"key": "institucional", "name": "Site da Mooduo", "href": "/institucional/dados",
       "module": "mooduo_institucional", "prefixes": ("/institucional",),
       "custom": True, "icon": "building", "color": "#0B6B57",
       "menus": [("Dados públicos", "/institucional/dados"), ("Ramos", "/institucional/ramos"),
                 ("Documentos", "/institucional/documentos"), ("Rodapé", "/institucional/rodape"),
                 ("Publicações", "/institucional/publicacoes")]}


def ligar() -> None:
    from .modulo_app import ligar as _ligar

    _ligar("mooduo_institucional", router, APP)


ligar()
