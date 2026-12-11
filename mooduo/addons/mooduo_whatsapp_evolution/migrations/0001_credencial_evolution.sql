-- Credencial compartilhada com o arquivo legado; instalação independente da Meta.
CREATE TABLE IF NOT EXISTS wa_credencial_arquivo (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  origem           text NOT NULL,              -- chave de settings de onde veio (ex.: servicos.wa_chave)
  valor_enc        text NOT NULL,              -- valor antigo cifrado (Fernet)
  kid              text,
  arquivado_em     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS wa_credencial_arquivo_origem ON wa_credencial_arquivo (company_id, origem);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['wa_credencial_arquivo'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;

