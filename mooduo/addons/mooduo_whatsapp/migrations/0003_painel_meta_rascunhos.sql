-- Only local drafts. Existing credential and webhook/dispatch routing remain untouched.
ALTER TABLE wa_modelo ADD COLUMN IF NOT EXISTS corpo text NOT NULL DEFAULT '';
ALTER TABLE wa_modelo ADD COLUMN IF NOT EXISTS botoes jsonb NOT NULL DEFAULT '[]'::jsonb;
CREATE TABLE IF NOT EXISTS wa_conta_rascunho (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome text NOT NULL,
  phone_number_id text NOT NULL,
  waba_id text NOT NULL,
  app_id text NOT NULL,
  criado_em timestamptz NOT NULL DEFAULT now(),
  atualizado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, phone_number_id)
);
ALTER TABLE wa_conta_rascunho ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_conta_rascunho FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS wa_conta_rascunho_empresa ON wa_conta_rascunho;
CREATE POLICY wa_conta_rascunho_empresa ON wa_conta_rascunho
 USING (company_id = ANY (mooduo_allowed_companies()))
 WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

