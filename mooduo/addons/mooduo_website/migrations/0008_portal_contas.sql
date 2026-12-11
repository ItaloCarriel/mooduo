-- Acesso externo ao Site. Não concede conta, grupo nem licença interna.
-- Site funciona sem E-commerce; não dependa do índice criado pela loja.
CREATE UNIQUE INDEX site_portal_site_empresa_id ON site_site(company_id,id);
CREATE TABLE site_portal_conta (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  email text NOT NULL CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
  senha_hash text,
  cliente_loja_id uuid,
  ativa boolean NOT NULL DEFAULT true,
  aceita_em timestamptz,
  UNIQUE (company_id, site_id, id),
  UNIQUE (company_id, site_id, parceiro_id),
  UNIQUE (company_id, site_id, email),
  UNIQUE (company_id, site_id, cliente_loja_id),
  FOREIGN KEY (company_id, site_id) REFERENCES site_site(company_id, id) ON DELETE CASCADE,
  CHECK (cliente_loja_id IS NULL OR senha_hash IS NULL)
);
CREATE TABLE site_portal_link (
  digest text PRIMARY KEY,
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  conta_id uuid NOT NULL,
  finalidade text NOT NULL CHECK (finalidade IN ('convite', 'redefinir')),
  expira_em timestamptz NOT NULL,
  FOREIGN KEY (company_id, site_id, conta_id)
    REFERENCES site_portal_conta(company_id, site_id, id) ON DELETE CASCADE
);
CREATE INDEX site_portal_link_conta ON site_portal_link (company_id, site_id, conta_id);
CREATE TABLE site_portal_sessao (
  digest text PRIMARY KEY,
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  conta_id uuid NOT NULL,
  expira_em timestamptz NOT NULL,
  FOREIGN KEY (company_id, site_id, conta_id)
    REFERENCES site_portal_conta(company_id, site_id, id) ON DELETE CASCADE
);
CREATE INDEX site_portal_sessao_conta ON site_portal_sessao (company_id, site_id, conta_id, expira_em);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['site_portal_conta','site_portal_link','site_portal_sessao'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
