-- Chave da API InfinitePay por empresa, cifrada (Fernet). Ver credenciais.py.
-- O texto cifrado fica só aqui; o histórico não guarda valor.
ALTER TABLE infinitepay_config ALTER COLUMN segredo_ref DROP NOT NULL;
ALTER TABLE infinitepay_cobranca ALTER COLUMN segredo_ref DROP NOT NULL;
CREATE TABLE infinitepay_credencial (
 company_id uuid PRIMARY KEY REFERENCES core_company(id),
 segredo_enc text NOT NULL,
 kid text NOT NULL,
 cadastrado_em timestamptz NOT NULL DEFAULT now(),
 cadastrado_por uuid REFERENCES core_user(id)
);
CREATE TABLE infinitepay_credencial_historico (
 id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
 acao text NOT NULL CHECK(acao IN ('cadastrar','alterar','remover')),
 usuario_id uuid REFERENCES core_user(id),
 quando timestamptz NOT NULL DEFAULT now()
);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['infinitepay_credencial','infinitepay_credencial_historico'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) '
   'WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t || '_company', t);
 END LOOP;
END $$;
