CREATE TABLE site_portal_documento (
  referencia uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  site_id uuid NOT NULL,
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  tipo text NOT NULL CHECK (tipo IN ('cotacao','venda','fatura','compra','ordem')),
  documento_id uuid NOT NULL,
  publicado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, site_id, parceiro_id, tipo, documento_id),
  FOREIGN KEY (company_id, site_id) REFERENCES site_site(company_id, id) ON DELETE CASCADE
);
ALTER TABLE site_portal_documento ENABLE ROW LEVEL SECURITY;
ALTER TABLE site_portal_documento FORCE ROW LEVEL SECURITY;
CREATE POLICY site_portal_documento_empresa ON site_portal_documento
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
