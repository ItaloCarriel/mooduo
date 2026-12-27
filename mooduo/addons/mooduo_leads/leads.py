"""Leads da campanha: normalização, regras e gravação com dedup.

Regras do Italo (27/12/2026): lead cai na nuvem central (cloud.mooduo.com.br),
nenhuma empresa de Rondônia entra na campanha (UF=RO é recusada na entrada) e
o mesmo lead não duplica — dedup por WhatsApp (só dígitos) e por e-mail.

Aceita dois formatos de entrada:
* genérico (formulário/landing/WhatsApp): nome, empresa, email, whatsapp/telefone,
  cidade, uf/estado, origem e utm_*;
* HubSpot (webhook de workflow): {"properties": {firstname, lastname, company,
  email, phone/mobilephone, city, state, hs_object_id, ...}} ou lista de eventos.
"""

from __future__ import annotations

import json
import os
import re

ETAPAS = ("novo", "conversa", "demonstracao", "teste", "cliente", "perdido")
UF_BLOQUEADA = "RO"


class LeadRecusado(ValueError):
    """Lead fora das regras da campanha (ex.: Rondônia) ou sem contato."""


def _texto(valor, limite=200) -> str:
    return str(valor or "").strip()[:limite]


def normalizar_whatsapp(valor) -> str | None:
    digitos = re.sub(r"\D", "", str(valor or ""))
    if digitos.startswith("55") and len(digitos) > 11:
        digitos = digitos[2:]
    return digitos or None


def normalizar_email(valor) -> str | None:
    email = _texto(valor, 320).lower()
    return email if "@" in email and "." in email.rsplit("@", 1)[-1] else None


def extrair_lead(corpo: dict) -> dict:
    """Um corpo JSON (genérico ou HubSpot) vira o lead normalizado, já com as regras aplicadas."""
    if not isinstance(corpo, dict):
        raise LeadRecusado("corpo inválido")
    props = corpo.get("properties") if isinstance(corpo.get("properties"), dict) else {}
    fonte = {**corpo, **props}

    nome = _texto(fonte.get("nome") or fonte.get("name"))
    if not nome:
        nome = _texto(f"{fonte.get('firstname', '')} {fonte.get('lastname', '')}")
    lead = {
        "nome": nome,
        "empresa": _texto(fonte.get("empresa") or fonte.get("company")),
        "email": normalizar_email(fonte.get("email")),
        "whatsapp": normalizar_whatsapp(fonte.get("whatsapp") or fonte.get("telefone")
                                        or fonte.get("phone") or fonte.get("mobilephone")),
        "cidade": _texto(fonte.get("cidade") or fonte.get("city"), 120),
        "uf": _texto(fonte.get("uf") or fonte.get("estado") or fonte.get("state"), 2).upper(),
        "origem": _texto(fonte.get("origem") or fonte.get("source") or "webhook", 80),
        "hubspot_id": _texto(fonte.get("hubspot_id") or fonte.get("hs_object_id"), 80) or None,
        "utm_source": _texto(fonte.get("utm_source"), 120),
        "utm_medium": _texto(fonte.get("utm_medium"), 120),
        "utm_campaign": _texto(fonte.get("utm_campaign"), 120),
    }
    if lead["uf"] == UF_BLOQUEADA:
        raise LeadRecusado("Rondônia fora da campanha")
    if not lead["email"] and not lead["whatsapp"]:
        raise LeadRecusado("lead sem e-mail nem WhatsApp")
    return lead


def gravar_lead(conn, lead: dict, payload: dict) -> tuple[str, bool]:
    """Grava ou atualiza o lead (dedup por e-mail/WhatsApp). Devolve (id, criado_agora)."""
    from mooduo.uuid7 import uuid7

    conn.execute("SELECT set_config('mooduo.leads_sistema', '1', true)")
    existente = conn.execute(
        """SELECT id FROM campanha_lead
            WHERE (%s::text IS NOT NULL AND lower(email) = %s)
               OR (%s::text IS NOT NULL AND whatsapp = %s)
            ORDER BY criado_em LIMIT 1""",
        (lead["email"], lead["email"], lead["whatsapp"], lead["whatsapp"]),
    ).fetchone()
    if existente:
        conn.execute(
            """UPDATE campanha_lead SET atualizado_em = now(),
                 nome = CASE WHEN %s <> '' THEN %s ELSE nome END,
                 empresa = CASE WHEN %s <> '' THEN %s ELSE empresa END,
                 email = coalesce(email, %s), whatsapp = coalesce(whatsapp, %s),
                 cidade = CASE WHEN %s <> '' THEN %s ELSE cidade END,
                 uf = CASE WHEN %s <> '' THEN %s ELSE uf END,
                 hubspot_id = coalesce(hubspot_id, %s), payload = %s::jsonb
               WHERE id = %s""",
            (lead["nome"], lead["nome"], lead["empresa"], lead["empresa"], lead["email"],
             lead["whatsapp"], lead["cidade"], lead["cidade"], lead["uf"], lead["uf"],
             lead["hubspot_id"], json.dumps(payload), existente[0]),
        )
        return str(existente[0]), False
    novo_id = uuid7()
    conn.execute(
        """INSERT INTO campanha_lead
             (id, nome, empresa, email, whatsapp, cidade, uf, origem, hubspot_id,
              utm_source, utm_medium, utm_campaign, payload)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)""",
        (novo_id, lead["nome"], lead["empresa"], lead["email"], lead["whatsapp"], lead["cidade"],
         lead["uf"], lead["origem"], lead["hubspot_id"], lead["utm_source"], lead["utm_medium"],
         lead["utm_campaign"], json.dumps(payload)),
    )
    return str(novo_id), True


def hubspot_payload(lead: dict) -> dict:
    """Lead no formato de contato do HubSpot (para enviar de volta/sincronizar)."""
    primeiro, _, resto = lead.get("nome", "").partition(" ")
    return {"properties": {
        "firstname": primeiro, "lastname": resto, "company": lead.get("empresa", ""),
        "email": lead.get("email") or "", "phone": lead.get("whatsapp") or "",
        "city": lead.get("cidade", ""), "state": lead.get("uf", ""),
        "lifecyclestage": "lead", "hs_lead_status": "NEW",
    }}


def enviar_ao_hubspot(lead: dict, *, abrir=None) -> str | None:
    """Cria/atualiza o contato no HubSpot se MOODUO_HUBSPOT_TOKEN estiver no ambiente.

    Sem token, não faz nada (a integração fica pronta, desligada). Nunca levanta:
    o lead já está gravado na nuvem; falha no HubSpot não pode derrubar o webhook.
    """
    token = os.environ.get("MOODUO_HUBSPOT_TOKEN", "").strip()
    if not token:
        return None
    import urllib.request

    corpo = json.dumps(hubspot_payload(lead)).encode()
    pedido = urllib.request.Request(
        "https://api.hubapi.com/crm/v3/objects/contacts", data=corpo, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with (abrir or urllib.request.urlopen)(pedido, timeout=10) as resposta:
            dados = json.loads(resposta.read().decode() or "{}")
        return str(dados.get("id") or "") or None
    except Exception:  # noqa: BLE001 — sincronização é melhor esforço
        return None
