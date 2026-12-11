ALTER TABLE ecommerce_cliente ALTER COLUMN email DROP NOT NULL;
ALTER TABLE ecommerce_cliente ALTER COLUMN senha_hash DROP NOT NULL;
ALTER TABLE ecommerce_cliente ADD CONSTRAINT ecommerce_cliente_senha_requer_email
  CHECK (senha_hash IS NULL OR email IS NOT NULL);

CREATE TABLE ecommerce_cliente_identidade (
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  provedor text NOT NULL CHECK(provedor IN ('google','sms')),
  sujeito text NOT NULL,
  cliente_id uuid NOT NULL,
  verificado_em timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id,site_id,provedor,sujeito),
  FOREIGN KEY (company_id,site_id,cliente_id)
    REFERENCES ecommerce_cliente(company_id,site_id,id) ON DELETE CASCADE
);
CREATE TABLE ecommerce_cliente_desafio (
  company_id uuid NOT NULL,
  site_id uuid NOT NULL,
  chave_hash text NOT NULL,
  navegador_hash text NOT NULL,
  provedor text NOT NULL CHECK(provedor IN ('google','sms')),
  dados jsonb NOT NULL,
  expira_em timestamptz NOT NULL,
  PRIMARY KEY (company_id,site_id,chave_hash),
  FOREIGN KEY (company_id,site_id)
    REFERENCES site_site(company_id,id) ON DELETE CASCADE
);
CREATE INDEX ecommerce_cliente_desafio_expiracao ON ecommerce_cliente_desafio (company_id,site_id,expira_em);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ecommerce_cliente_identidade','ecommerce_cliente_desafio'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))',t || '_company',t);
 END LOOP;
END $$;
