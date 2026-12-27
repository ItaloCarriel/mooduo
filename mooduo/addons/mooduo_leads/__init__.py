"""mooduo_leads — recebimento de leads da campanha na nuvem central.

Webhook autenticado em ``POST /integracoes/leads/webhook`` (segredo no ambiente,
``MOODUO_LEADS_SEGREDO``) e fila em ``/leads`` para administradores. Dedup por
WhatsApp/e-mail, UF=RO recusada na entrada e sincronização opcional com o
HubSpot quando ``MOODUO_HUBSPOT_TOKEN`` estiver no ambiente.
"""
