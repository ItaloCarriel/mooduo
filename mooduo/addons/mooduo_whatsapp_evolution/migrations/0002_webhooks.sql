CREATE TABLE IF NOT EXISTS evo_webhook (
  company_id uuid PRIMARY KEY REFERENCES core_company(id),
  digest bytea NOT NULL,
  ativo boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS evo_webhook_evento (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  tipo text NOT NULL CHECK (tipo IN ('messages.upsert','messages.update','connection.update')),
  origem text NOT NULL CHECK (origem IN ('evolution','teste')),
  dedup bytea NOT NULL,
  recebido_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id,dedup)
);
CREATE INDEX IF NOT EXISTS evo_webhook_evento_empresa_data ON evo_webhook_evento (company_id, recebido_em DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['evo_webhook','evo_webhook_evento'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
