-- mooduo_leads 0001 — leads da campanha recebidos na nuvem central (cloud.mooduo.com.br).
-- Sem company_id: o lead é da campanha do próprio Mooduo, antes de virar cliente/empresa.
-- Só o webhook e a tela /leads (admin) acessam, com a marca de sessão mooduo.leads_sistema = '1'.
-- Dedup: um lead por e-mail (minúsculas) e um por WhatsApp (só dígitos), quando informados.

CREATE TABLE IF NOT EXISTS campanha_lead (
  id            uuid PRIMARY KEY,
  criado_em     timestamptz NOT NULL DEFAULT now(),
  atualizado_em timestamptz NOT NULL DEFAULT now(),
  nome          text NOT NULL DEFAULT '',
  empresa       text NOT NULL DEFAULT '',
  email         text,
  whatsapp      text,
  cidade        text NOT NULL DEFAULT '',
  uf            text NOT NULL DEFAULT '',
  origem        text NOT NULL DEFAULT '',
  etapa         text NOT NULL DEFAULT 'novo'
                CHECK (etapa IN ('novo', 'conversa', 'demonstracao', 'teste', 'cliente', 'perdido')),
  hubspot_id    text,
  utm_source    text NOT NULL DEFAULT '',
  utm_medium    text NOT NULL DEFAULT '',
  utm_campaign  text NOT NULL DEFAULT '',
  payload       jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE UNIQUE INDEX IF NOT EXISTS campanha_lead_email_unico
  ON campanha_lead (lower(email)) WHERE email IS NOT NULL AND email <> '';
CREATE UNIQUE INDEX IF NOT EXISTS campanha_lead_whatsapp_unico
  ON campanha_lead (whatsapp) WHERE whatsapp IS NOT NULL AND whatsapp <> '';
CREATE INDEX IF NOT EXISTS campanha_lead_criado ON campanha_lead (criado_em DESC);
CREATE INDEX IF NOT EXISTS campanha_lead_etapa ON campanha_lead (etapa, criado_em DESC);

ALTER TABLE campanha_lead ENABLE ROW LEVEL SECURITY;
ALTER TABLE campanha_lead FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS campanha_lead_sistema ON campanha_lead;
CREATE POLICY campanha_lead_sistema ON campanha_lead
  USING (current_setting('mooduo.leads_sistema', true) = '1')
  WITH CHECK (current_setting('mooduo.leads_sistema', true) = '1');
