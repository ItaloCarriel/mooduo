-- Preferências do Checkout Pro e notificações isoladas por empresa.
CREATE TABLE ecommerce_mp_config (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id),
    ativo boolean NOT NULL DEFAULT false,
    pix boolean NOT NULL,
    cartao boolean NOT NULL,
    origem text NOT NULL,
    vendedor text NOT NULL,
    acesso_cifrado text NOT NULL,
    assinatura_cifrada text NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id,id)
);
CREATE UNIQUE INDEX ecommerce_mp_config_ativa ON ecommerce_mp_config(company_id) WHERE ativo;
ALTER TABLE ecommerce_pedido ADD CONSTRAINT ecommerce_pedido_company_id_unique UNIQUE (company_id,id);
CREATE TABLE ecommerce_mp_checkout (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    pedido_id uuid NOT NULL UNIQUE,
    config_id uuid NOT NULL,
    metodo text NOT NULL CHECK (metodo IN ('pix','cartao')),
    centavos integer NOT NULL CHECK (centavos BETWEEN 100 AND 999999999),
    estado text NOT NULL DEFAULT 'fila' CHECK (estado IN ('fila','enviando','aberto','incerto','pago','divergencia','expirado')),
    url text,
    preferencia text,
    pagamento_id text UNIQUE,
    criado_em timestamptz NOT NULL DEFAULT now(),
    enviado_em timestamptz,
    expira_em timestamptz NOT NULL,
    pago_em timestamptz,
    FOREIGN KEY (company_id,pedido_id) REFERENCES ecommerce_pedido(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY (company_id,config_id) REFERENCES ecommerce_mp_config(company_id,id),
    UNIQUE (company_id,id)
);
CREATE INDEX ecommerce_mp_checkout_fila ON ecommerce_mp_checkout(company_id,estado,criado_em);
CREATE TABLE ecommerce_mp_evento (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    checkout_id uuid NOT NULL,
    pagamento_id text NOT NULL,
    request_id text NOT NULL,
    estado text NOT NULL DEFAULT 'fila' CHECK (estado IN ('fila','ok','divergencia')),
    tentativas integer NOT NULL DEFAULT 0,
    proxima_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (company_id,checkout_id) REFERENCES ecommerce_mp_checkout(company_id,id) ON DELETE CASCADE,
    UNIQUE (checkout_id,request_id)
);
CREATE INDEX ecommerce_mp_evento_fila ON ecommerce_mp_evento(company_id,estado,proxima_em);
DO $$ DECLARE tabela text; BEGIN
 FOREACH tabela IN ARRAY ARRAY['ecommerce_mp_config','ecommerce_mp_checkout','ecommerce_mp_evento'] LOOP
   EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',tabela);
   EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',tabela);
   EXECUTE format('CREATE POLICY ecommerce_empresa ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))',tabela);
 END LOOP;
END $$;
