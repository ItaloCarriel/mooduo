CREATE UNIQUE INDEX ecommerce_site_empresa_id ON site_site (company_id,id);
CREATE TABLE ecommerce_categoria (
  id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
  site_id uuid NOT NULL,
  FOREIGN KEY (company_id,site_id) REFERENCES site_site(company_id,id) ON DELETE CASCADE,
  nome text NOT NULL CHECK (length(nome) BETWEEN 1 AND 100),
  UNIQUE (company_id,site_id,id)
);
CREATE UNIQUE INDEX ecommerce_categoria_nome ON ecommerce_categoria (site_id,lower(nome));
CREATE TABLE ecommerce_publicacao (
  id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
  site_id uuid NOT NULL,
  FOREIGN KEY (company_id,site_id) REFERENCES site_site(company_id,id) ON DELETE CASCADE,
  produto_id uuid NOT NULL REFERENCES core_produto(id),
  categoria_id uuid,
  descricao text NOT NULL DEFAULT '' CHECK (length(descricao)<=2000),
  publicado boolean NOT NULL DEFAULT true,
  UNIQUE (site_id,produto_id),
  FOREIGN KEY (company_id,site_id,categoria_id) REFERENCES ecommerce_categoria(company_id,site_id,id)
);
CREATE TABLE ecommerce_pedido (
  id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
  site_id uuid NOT NULL,
  FOREIGN KEY (company_id,site_id) REFERENCES site_site(company_id,id) ON DELETE RESTRICT,
  chave uuid NOT NULL, numero text NOT NULL UNIQUE,
  criado_em timestamptz NOT NULL DEFAULT now(),
  nome text NOT NULL, email text NOT NULL, telefone text NOT NULL DEFAULT '',
  cep text NOT NULL DEFAULT '', endereco text NOT NULL DEFAULT '',
  itens jsonb NOT NULL, subtotal numeric(16,2) NOT NULL CHECK (subtotal>0),
  frete numeric(16,2) NOT NULL CHECK (frete>=0),
  entrega text NOT NULL, pagamento text NOT NULL,
  estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','recebido','pago','cancelado')),
  venda_id uuid REFERENCES venda_pedido(id),
  UNIQUE (site_id,chave)
);
CREATE INDEX ecommerce_pedido_timeline ON ecommerce_pedido (site_id,criado_em DESC);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ecommerce_categoria','ecommerce_publicacao','ecommerce_pedido'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))',t || '_company',t);
 END LOOP;
END $$;
