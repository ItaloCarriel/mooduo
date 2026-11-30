-- Etiquetas gerenciais: cadastro por empresa (pedidos, compras, faturas e serviços as usam).
CREATE TABLE IF NOT EXISTS etiqueta_gerencial (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  cor         text DEFAULT '#0B6B57',
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
ALTER TABLE etiqueta_gerencial ENABLE ROW LEVEL SECURITY;
ALTER TABLE etiqueta_gerencial FORCE ROW LEVEL SECURITY;
CREATE POLICY etiqueta_gerencial_company ON etiqueta_gerencial
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
