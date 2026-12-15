"""App Site da Mooduo (base central, ``mooduo_institucional``): dados públicos, ramos do site, documentos legais e o
histórico de publicações, com as ações Publicar site e Publicar documento.

Usa as telas genéricas (``records``) com as views do módulo. Só existe com o módulo instalado (``ROTAS_SOB_DEMANDA``).
As regras (documento publicado não muda, publicação só com o que a especificação pede) estão no módulo e no banco.
A publicação grava o snapshot na pasta ``MOODUO_SITE_SNAPSHOT_DIR``, que o servidor do site público lê; o endereço
público vem de ``MOODUO_SITE_URL_PUBLICA`` (ex.: https://mooduo.com.br).
"""

from __future__ import annotations

import os
import pathlib
import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_institucional import servico as IS
from ..addons.mooduo_institucional.models import InstErro
from ..orm import AccessError
from .app import env_of, friendly_error, load_context, toast
from .records import CONFIG, _aux, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE = "/institucional"


def _pasta_do_site() -> pathlib.Path:
    return pathlib.Path(os.environ.get("MOODUO_SITE_SNAPSHOT_DIR", "/app/data/site"))


def _mensagem(exc: Exception) -> str:
    if isinstance(exc, (InstErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def botoes_dados(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"{BASE}/publicar", "label": "Publicar site", "primary": True,
             "confirm": "Publica o site com os dados atuais: páginas, planos e documentos vigentes. Se faltar algo, "
                        "nada é publicado e a mensagem diz o que falta.",
             "confirm_title": "Publicar o site?"}]


def botoes_documento(rec) -> list[dict]:
    if not rec or not rec.id or rec.publicado_em:
        return []
    return [{"url": f"{BASE}/documentos/{rec.id}/publicar", "label": "Publicar documento", "primary": True,
             "confirm": "Depois de publicado, o texto não muda: para corrigir, publica-se outro número.",
             "confirm_title": "Publicar este documento?"}]


def _cfg(base, title, one, plural, new_label, *, empty_text="", **extra):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text)
    cfg["app"] = "institucional"
    cfg["no_archive"] = True             # nenhum desses registros tem "ativo": nada some, só se muda ou se publica
    cfg.update(extra)
    return cfg


CONFIG["inst.dados"] = _cfg(
    f"{BASE}/dados", "Dados públicos", "cadastro do site", "cadastros do site", "Cadastrar dados do site",
    empty_text="Cadastre o WhatsApp, o e-mail público e o encarregado de dados antes de publicar o site.",
    flow_buttons=botoes_dados)
CONFIG["inst.ramo"] = _cfg(
    f"{BASE}/ramos", "Ramos do site", "ramo do site", "ramos do site", "Novo ramo do site",
    empty_text="Os ramos que aparecem no site, com o rótulo comercial e até três linhas do que já vem com ele.")
CONFIG["inst.documento"] = _cfg(
    f"{BASE}/documentos", "Documentos legais", "documento legal", "documentos legais", "Novo documento legal",
    empty_text="A Política de privacidade e os Termos de uso vigentes são exigidos para publicar o site.",
    flow_buttons=botoes_documento)
CONFIG["inst.publicacao"] = _cfg(
    f"{BASE}/publicacoes", "Publicações do site", "publicação do site", "publicações do site", "Publicar site",
    empty_text="Nenhuma publicação ainda. Publique pela ficha de Dados públicos.")


def _registrar_telas(base: str, model: str, *, com_cadastro: bool = True) -> None:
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

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    if com_cadastro:
        router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])


_registrar_telas(f"{BASE}/dados", "inst.dados")
_registrar_telas(f"{BASE}/ramos", "inst.ramo")
_registrar_telas(f"{BASE}/documentos", "inst.documento")
_registrar_telas(f"{BASE}/publicacoes", "inst.publicacao", com_cadastro=False)


@router.get(f"{BASE}/publicacoes/novo")
async def publicacao_nova(request: Request):
    """A publicação não é cadastro: é a ação da ficha de Dados públicos."""
    toast(request, "info", "Para publicar, abra a ficha de Dados públicos e use Publicar site.")
    return RedirectResponse(f"{BASE}/publicacoes", status_code=303)


@router.post(f"{BASE}/publicar")
def publicar_site(request: Request):
    volta = f"{BASE}/dados"
    try:
        url = os.environ.get("MOODUO_SITE_URL_PUBLICA", "").strip()
        if not url:
            raise InstErro("Defina MOODUO_SITE_URL_PUBLICA com o endereço do site (ex.: https://mooduo.com.br).")
        with env_of(load_context(request)) as env:
            numero = IS.publicar(env, diretorio=_pasta_do_site(), url_base=url,
                                 criado_por=str(env.user_id) if env.user_id else None)
    except Exception as exc:  # noqa: BLE001 — a mensagem vai para a pessoa; a transação já voltou
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", f"Site publicado (publicação {numero}).")
    return RedirectResponse(volta, status_code=303)


@router.post(f"{BASE}/documentos/{{rid:uuid}}/publicar")
def publicar_documento(request: Request, rid: uuid.UUID):
    volta = f"{BASE}/documentos/{rid}"
    try:
        with env_of(load_context(request)) as env:
            IS.publicar_documento(env, rid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Documento publicado. Publique o site para ele entrar no ar.")
    return RedirectResponse(volta, status_code=303)

