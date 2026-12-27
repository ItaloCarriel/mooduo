"""Leads da campanha: webhook autenticado, dedup, bloqueio de RO e formato HubSpot."""

import json

import pytest

from mooduo.addons.mooduo_leads.leads import LeadRecusado, extrair_lead, hubspot_payload

SEGREDO = "segredo-de-teste-leads"


def test_extrair_lead_generico_e_hubspot():
    lead = extrair_lead({"nome": "Ana", "empresa": "Loja A", "email": "ANA@Loja.com",
                         "whatsapp": "+55 (92) 99999-0001", "cidade": "Manaus", "uf": "am"})
    assert lead["email"] == "ana@loja.com" and lead["whatsapp"] == "92999990001" and lead["uf"] == "AM"

    hub = extrair_lead({"properties": {"firstname": "Bia", "lastname": "Souza", "company": "Loja B",
                                       "email": "bia@loja.com", "phone": "91988880002",
                                       "city": "Belém", "state": "PA", "hs_object_id": "123"}})
    assert hub["nome"] == "Bia Souza" and hub["hubspot_id"] == "123"
    assert hubspot_payload(hub)["properties"]["email"] == "bia@loja.com"


def test_rondonia_e_sem_contato_sao_recusados():
    with pytest.raises(LeadRecusado):
        extrair_lead({"nome": "X", "email": "x@loja.com", "uf": "RO"})
    with pytest.raises(LeadRecusado):
        extrair_lead({"nome": "X", "uf": "AM"})


def _estado(conn, estado):
    conn.execute("UPDATE mooduo_module_state SET state = %s WHERE name = 'mooduo_leads'", (estado,))


def test_webhook_leads_grava_dedup_e_recusa_ro(database, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.web.app import app

    monkeypatch.setenv("MOODUO_LEADS_SEGREDO", SEGREDO)
    with db.init_pool().connection() as conn:
        anterior = conn.execute(
            "SELECT state FROM mooduo_module_state WHERE name = 'mooduo_leads'").fetchone()
    assert anterior is not None, "mooduo_leads precisa estar registrado no banco de teste"

    corpo = {"nome": "Ana Teste", "empresa": "Loja Teste Leads", "email": "ana.teste@loja-leads.com",
             "whatsapp": "92999990001", "cidade": "Manaus", "uf": "AM", "origem": "teste"}
    try:
        with TestClient(app) as c:
            with db.init_pool().connection() as conn:
                _estado(conn, "installed")
            # sem segredo: 404, nada aberto por acidente
            assert c.post("/integracoes/leads/webhook", json=corpo).status_code == 404
            cab = {"x-mooduo-segredo": SEGREDO}
            r = c.post("/integracoes/leads/webhook", json=corpo, headers=cab)
            assert r.status_code == 200 and r.json()["resultados"][0]["criado"] is True
            # mesmo WhatsApp de novo: dedup, não cria outro
            r2 = c.post("/integracoes/leads/webhook",
                        json={**corpo, "email": "outro@loja-leads.com"}, headers=cab)
            assert r2.status_code == 200 and r2.json()["resultados"][0]["criado"] is False
            assert r2.json()["resultados"][0]["id"] == r.json()["resultados"][0]["id"]
            # Rondônia: recusado
            r3 = c.post("/integracoes/leads/webhook",
                        json={**corpo, "email": "ro@loja.com", "whatsapp": "69999990003", "uf": "RO"},
                        headers=cab)
            assert r3.status_code == 422
            # formato HubSpot em lista
            r4 = c.post("/integracoes/leads/webhook", headers=cab, json=[{"properties": {
                "firstname": "Bia", "email": "bia.teste@loja-leads.com", "state": "PA",
                "hs_object_id": "999"}}])
            assert r4.status_code == 200 and r4.json()["resultados"][0]["criado"] is True
    finally:
        with db.init_pool().connection() as conn:
            with db.env_transaction(conn, user_id=None, company_id=None, company_ids=[]):
                conn.execute("SELECT set_config('mooduo.leads_sistema', '1', true)")
                conn.execute("DELETE FROM campanha_lead WHERE email LIKE '%@loja-leads.com'")
            _estado(conn, anterior[0])
