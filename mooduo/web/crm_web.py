"""App CRM (base central, ``mooduo_crm``): leads em kanban por etapa, lista e ficha, e a ação Anonimizar (pedido do
titular, LGPD).

Usa as telas genéricas (``records``: lista com busca, kanban, Novo, arquivar) com as views do módulo. O roteador
entra pelo próprio módulo (``modulo_app.ligar``), sem editar ``app.py``. As regras (consentimento só leitura,
anonimização sem volta) estão no módulo e no banco, não aqui.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_crm import servico as CS
from ..addons.mooduo_crm.models import ESTADOS, CrmErro
from ..orm import AccessError
from .app import env_of, friendly_error, load_context, toast
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE = "/crm/leads"


def botoes_lead(rec) -> list[dict]:
    if not rec or not rec.id or rec.anonimizado_em:
        return []
    return [{"url": f"{BASE}/{rec.id}/anonimizar", "label": "Anonimizar",
             "confirm": "Use só a pedido do titular. Nome, e-mail, telefone, empresa e mensagem são apagados para "
                        "sempre; "
                        "a etapa, a origem, as datas e o registro do consentimento ficam.",
             "confirm_title": "Anonimizar este lead?"}]


_cfg = _aux(BASE, "Leads", "lead", "leads", "Novo lead",
            empty_text="Os leads do site e do teste grátis chegam aqui com o consentimento registrado. Indicações "
                       "você cadastra em Novo lead.")
_cfg.update({"app": "crm", "default_view": "kanban", "view_key": "crm_leads", "flow_buttons": botoes_lead,
             "stages": list(ESTADOS),
             "archive_one": "some das buscas e do kanban; os dados e o consentimento continuam guardados.",
             "archive_many": "Os leads selecionados somem das buscas e do kanban; nada é apagado."})
CONFIG["crm.lead"] = _cfg


@router.get(BASE, response_class=HTMLResponse)
async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                view: str | None = None, offset: int = 0):
    return list_page(request, "crm.lead", q, f, g, view, offset)


@router.get(BASE + "/novo", response_class=HTMLResponse)
async def novo(request: Request):
    return form_new(request, "crm.lead")


@router.post(BASE)
async def criar(request: Request):
    return await form_create(request, "crm.lead")


@router.get(BASE + "/{rid:uuid}", response_class=HTMLResponse)
async def abrir(request: Request, rid: uuid.UUID):
    return form_open(request, "crm.lead", rid)


@router.post(BASE + "/{rid:uuid}")
async def salvar(request: Request, rid: uuid.UUID):
    return await form_save(request, "crm.lead", rid)


@router.post(BASE + "/arquivar")
async def arquivar_lote(request: Request):
    form = await request.form()
    return bulk_archive(request, "crm.lead", form.getlist("ids"), form.get("back") or BASE)


@router.post(BASE + "/{rid:uuid}/arquivar")
async def arquivar_um(request: Request, rid: uuid.UUID):
    return bulk_archive(request, "crm.lead", [str(rid)], BASE)


@router.post(BASE + "/{rid:uuid}/anonimizar")
def anonimizar(request: Request, rid: uuid.UUID):
    volta = f"{BASE}/{rid}"
    try:
        with env_of(load_context(request)) as env:
            lead = env["crm.lead"].browse([rid])
            if not lead:
                raise CrmErro("Lead não encontrado nesta empresa.")
            CS.anonimizar(env, lead)
    except Exception as exc:  # noqa: BLE001 — a mensagem vai para a pessoa; a transação já voltou
        toast(request, "error", str(exc) if isinstance(exc, (CrmErro, AccessError)) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Lead anonimizado: nome, e-mail, telefone, empresa e mensagem foram apagados.")
    return RedirectResponse(volta, status_code=303)


# Verde da marca (seção 7.1). Ícone de linha do _ui.html, sem arquivo protegido.
APP = {"key": "crm", "name": "CRM", "href": BASE, "module": "mooduo_crm", "prefixes": ("/crm",),
       "custom": True, "icon": "users", "color": "#0B6B57", "menus": [("Leads", BASE)]}


def ligar() -> None:
    from .modulo_app import ligar as _ligar

    _ligar("mooduo_crm", router, APP)


ligar()
