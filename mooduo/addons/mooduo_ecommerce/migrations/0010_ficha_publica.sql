ALTER TABLE ecommerce_publicacao ADD COLUMN video_url text NOT NULL DEFAULT '',
  ADD COLUMN garantia text NOT NULL DEFAULT '',
  ADD COLUMN grupo_variante text NOT NULL DEFAULT '' CHECK (length(grupo_variante)<=80),
  ADD COLUMN rotulo_variante text NOT NULL DEFAULT '' CHECK (length(rotulo_variante)<=50),
  ADD UNIQUE(company_id,site_id,produto_id);
ALTER TABLE site_midia ADD UNIQUE(company_id,site_id,id);
CREATE TABLE ecommerce_foto (
  company_id uuid NOT NULL, site_id uuid NOT NULL, produto_id uuid NOT NULL, midia_id uuid NOT NULL,
  posicao smallint NOT NULL CHECK(posicao BETWEEN 1 AND 8),
  PRIMARY KEY(company_id,site_id,produto_id,posicao),
  UNIQUE(company_id,site_id,produto_id,midia_id),
  FOREIGN KEY(company_id,site_id,produto_id) REFERENCES ecommerce_publicacao(company_id,site_id,produto_id) ON DELETE CASCADE,
  FOREIGN KEY(company_id,site_id,midia_id) REFERENCES site_midia(company_id,site_id,id) ON DELETE CASCADE
);
ALTER TABLE ecommerce_foto ENABLE ROW LEVEL SECURITY;
ALTER TABLE ecommerce_foto FORCE ROW LEVEL SECURITY;
CREATE POLICY ecommerce_foto_company ON ecommerce_foto
  USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
