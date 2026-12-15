-- Checkout da loja é separado da cobrança da fatura: não inventa título contábil.
CREATE TABLE ecommerce_infinitepay_config (
    company_id uuid PRIMARY KEY REFERENCES core_company(id),
    ativo boolean NOT NULL DEFAULT false,
    pix boolean NOT NULL DEFAULT true,
    baixa_automatica boolean NOT NULL DEFAULT false
);
CREATE TABLE ecommerce_infinitepay_checkout (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id),
    pedido_id uuid NOT NULL REFERENCES ecommerce_pedido(id) ON DELETE CASCADE UNIQUE,
    config_id uuid NOT NULL,
    diario_id uuid NOT NULL REFERENCES fin_diario(id),
    handle text NOT NULL,
    segredo_ref text NOT NULL,
    base_url text NOT NULL,
    pix boolean NOT NULL DEFAULT true,
    centavos bigint NOT NULL CHECK (centavos BETWEEN 100 AND 999999999),
    estado text NOT NULL DEFAULT 'fila'
       CHECK (estado IN ('fila','enviando','aberto','incerto','pago','divergencia')),
    url text, expira_em timestamptz NOT NULL, criado_em timestamptz NOT NULL DEFAULT now(),
    enviado_em timestamptz,
    nsu text UNIQUE, slug text,
    pago_em timestamptz, metodo text, pago_centavos bigint,
    baixa_ids jsonb, financeiro_tentado_em timestamptz,
    financeiro text NOT NULL DEFAULT 'pendente' CHECK (financeiro IN ('pendente','baixada','divergencia'))
);
CREATE INDEX ecommerce_ip_checkout_fila ON ecommerce_infinitepay_checkout (company_id,estado,criado_em);
CREATE TABLE ecommerce_infinitepay_evento (
    checkout_id uuid NOT NULL REFERENCES ecommerce_infinitepay_checkout(id) ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES core_company(id),
    nsu text NOT NULL, slug text NOT NULL,
    tentativas integer NOT NULL DEFAULT 0,
    proxima_em timestamptz NOT NULL DEFAULT now(),
    estado text NOT NULL DEFAULT 'fila' CHECK (estado IN ('fila','ok','divergencia')),
    PRIMARY KEY (checkout_id,nsu,slug)
);
CREATE INDEX ecommerce_ip_evento_fila ON ecommerce_infinitepay_evento (company_id,estado,proxima_em);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ecommerce_infinitepay_config','ecommerce_infinitepay_checkout','ecommerce_infinitepay_evento'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY ecommerce_company ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))',t);
 END LOOP;
END $$;
