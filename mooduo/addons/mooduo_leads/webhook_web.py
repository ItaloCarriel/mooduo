"""Leads da campanha na nuvem central.

* ``POST /integracoes/leads/webhook`` — recebe lead do formulário/landing, do
  WhatsApp ou de um workflow do HubSpot. Exige o cabeçalho ``x-mooduo-segredo``
  igual a ``MOODUO_LEADS_SEGREDO`` do ambiente; sem o segredo configurado (ou
  com o módulo desinstalado), responde 404 — nada fica aberto por acidente.
  UF=RO é recusada (422) e o mesmo lead não duplica (dedup WhatsApp/e-mail).
* ``GET /leads`` — fila dos leads, só para administradores.
* ``POST /leads/{id}/etapa`` — move o lead no funil (novo → conversa →
  demonstração → teste → cliente/perdido).
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .leads import ETAPAS, LeadRecusado, enviar_ao_hubspot, extrair_lead, gravar_lead

log = logging.getLogger("mooduo.leads.webhook")
router = APIRouter()
LIMITE_CORPO = 256 * 1024


def _instalado(conn) -> bool:
    row = conn.execute(
        "SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_leads' AND state = 'installed'"
    ).fetchone()
    return bool(row)


def _segredo_ok(request: Request) -> bool:
    esperado = os.environ.get("MOODUO_LEADS_SEGREDO", "").strip()
    if not esperado:
        return False
    return hmac.compare_digest(request.headers.get("x-mooduo-segredo", ""), esperado)


@router.post("/integracoes/leads/webhook")
async def leads_webhook(request: Request):
    from mooduo import db

    if not _segredo_ok(request):
        return JSONResponse({"ok": False}, status_code=404)
    corpo_bruto = await request.body()
    if len(corpo_bruto) > LIMITE_CORPO:
        return JSONResponse({"ok": False}, status_code=413)
    try:
        corpo = json.loads(corpo_bruto.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JSONResponse({"ok": False, "detail": "JSON inválido"}, status_code=400)
    eventos = corpo if isinstance(corpo, list) else [corpo]
    resultados = []
    try:
        with db.init_pool().connection() as conn:
            if not _instalado(conn):
                return JSONResponse({"ok": False}, status_code=404)
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                for evento in eventos:
                    try:
                        lead = extrair_lead(evento)
                    except LeadRecusado as exc:
                        resultados.append({"ok": False, "detail": str(exc)})
                        continue
                    lead_id, criado = gravar_lead(conn, lead, evento)
                    resultados.append({"ok": True, "id": lead_id, "criado": criado, "_lead": lead})
    except Exception:  # noqa: BLE001 — quem chama tenta de novo sem 2xx
        log.exception("webhook leads: falha ao gravar")
        return JSONResponse({"ok": False}, status_code=500)
    for resultado in resultados:
        lead = resultado.pop("_lead", None)
        if lead and resultado.get("criado") and not lead.get("hubspot_id"):
            enviar_ao_hubspot(lead)  # melhor esforço; sem token no ambiente, não faz nada
    recusados = [r for r in resultados if not r["ok"]]
    if recusados and len(recusados) == len(resultados):
        return JSONResponse({"ok": False, "resultados": resultados}, status_code=422)
    return JSONResponse({"ok": True, "resultados": resultados})


def _admin(request: Request):
    from mooduo.web.app import NotLogged, load_context, toast

    try:
        ctx = load_context(request)
    except NotLogged:
        return None
    if not ctx["user"].get("is_admin"):
        toast(request, "error", "Só administradores veem os leads da campanha.")
        return None
    return ctx


@router.get("/leads", response_class=HTMLResponse)
def leads_pagina(request: Request, etapa: str = ""):
    from mooduo import db
    from mooduo.web.app import render

    ctx = _admin(request)
    if ctx is None:
        return RedirectResponse("/", status_code=303)
    filtro = etapa if etapa in ETAPAS else ""
    with db.init_pool().connection() as conn:
        with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
            conn.execute("SELECT set_config('mooduo.leads_sistema', '1', true)")
            linhas = conn.execute(
                """SELECT id, criado_em, nome, empresa, email, whatsapp, cidade, uf, origem, etapa
                     FROM campanha_lead
                    WHERE (%s = '' OR etapa = %s)
                    ORDER BY criado_em DESC LIMIT 300""",
                (filtro, filtro),
            ).fetchall()
            contagens = dict(conn.execute(
                "SELECT etapa, count(*) FROM campanha_lead GROUP BY 1").fetchall())
    leads = [{"id": str(r[0]), "criado_em": r[1], "nome": r[2], "empresa": r[3], "email": r[4] or "",
              "whatsapp": r[5] or "", "cidade": r[6], "uf": r[7], "origem": r[8], "etapa": r[9]}
             for r in linhas]
    return render(request, "leads_campanha.html", ctx, leads=leads, etapas=ETAPAS,
                  etapa_atual=filtro, contagens=contagens)


@router.post("/leads/{lead_id}/etapa")
def leads_etapa(request: Request, lead_id: uuid.UUID, etapa: str = Form("")):
    from mooduo import db
    from mooduo.web.app import toast

    ctx = _admin(request)
    if ctx is None:
        return RedirectResponse("/", status_code=303)
    if etapa in ETAPAS:
        with db.init_pool().connection() as conn:
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                conn.execute("SELECT set_config('mooduo.leads_sistema', '1', true)")
                conn.execute("UPDATE campanha_lead SET etapa = %s, atualizado_em = now() WHERE id = %s",
                             (etapa, lead_id))
        toast(request, "success", "Etapa do lead atualizada.")
    return RedirectResponse("/leads", status_code=303)
