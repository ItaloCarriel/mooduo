CREATE TABLE ecommerce_avaliacao (
 id uuid PRIMARY KEY, company_id uuid NOT NULL, site_id uuid NOT NULL, cliente_id uuid NOT NULL,
 produto_id uuid NOT NULL REFERENCES core_produto(id),
 nota smallint NOT NULL CHECK (nota BETWEEN 1 AND 5),
 comentario text NOT NULL CHECK (length(comentario) <= 1500),
 foto bytea CHECK (octet_length(foto) <= 524288),
 estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','publicada','oculta')),
 criado_em timestamptz NOT NULL DEFAULT now(), moderado_em timestamptz,
 UNIQUE (company_id,site_id,produto_id,cliente_id),
 FOREIGN KEY (company_id,site_id,cliente_id)
   REFERENCES ecommerce_cliente(company_id,site_id,id) ON DELETE CASCADE
);
CREATE INDEX ecommerce_avaliacao_publica ON ecommerce_avaliacao
 (company_id,site_id,produto_id,criado_em DESC) WHERE estado='publicada';
CREATE INDEX ecommerce_avaliacao_moderacao ON ecommerce_avaliacao (company_id,site_id,estado,criado_em DESC);
ALTER TABLE ecommerce_avaliacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE ecommerce_avaliacao FORCE ROW LEVEL SECURITY;
CREATE POLICY ecommerce_avaliacao_company ON ecommerce_avaliacao
 USING (company_id=ANY(mooduo_allowed_companies()))
 WITH CHECK (company_id=ANY(mooduo_allowed_companies()));
