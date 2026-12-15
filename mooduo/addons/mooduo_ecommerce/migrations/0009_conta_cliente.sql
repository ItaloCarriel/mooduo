CREATE TABLE ecommerce_cliente (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  nome text NOT NULL CHECK (length(nome) BETWEEN 2 AND 120),
  email text NOT NULL CHECK (length(email) BETWEEN 3 AND 254),
  senha_hash text NOT NULL,
  ativo boolean NOT NULL DEFAULT true,
  criado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id,site_id,id),
  UNIQUE (company_id,site_id,email),
  FOREIGN KEY (company_id,site_id) REFERENCES site_site(company_id,id) ON DELETE CASCADE
);
CREATE TABLE ecommerce_cliente_sessao (
  token_hash text PRIMARY KEY,
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  cliente_id uuid NOT NULL,
  expira_em timestamptz NOT NULL,
  FOREIGN KEY(company_id,site_id,cliente_id)
    REFERENCES ecommerce_cliente(company_id,site_id,id) ON DELETE CASCADE
);
CREATE INDEX ecommerce_sessao_expirada ON ecommerce_cliente_sessao (company_id,site_id,expira_em);
ALTER TABLE ecommerce_pedido ADD COLUMN cliente_loja_id uuid,
  ADD FOREIGN KEY (company_id,site_id,cliente_loja_id) REFERENCES ecommerce_cliente(company_id,site_id,id);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ecommerce_cliente','ecommerce_cliente_sessao'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))',t || '_company',t);
 END LOOP;
END $$;
