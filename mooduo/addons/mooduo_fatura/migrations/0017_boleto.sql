-- Boleto da parcela: o código de barras fica na parcela; o PDF vai numa tabela à parte
-- (a parcela é lida o tempo todo e não deve arrastar o arquivo junto).
ALTER TABLE fin_parcela ADD COLUMN boleto_codigo text;

CREATE TABLE fin_parcela_boleto (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  parcela_id  uuid NOT NULL UNIQUE REFERENCES fin_parcela(id) ON DELETE CASCADE,
  nome        text,
  pdf         bytea
);
ALTER TABLE fin_parcela_boleto ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_parcela_boleto FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_parcela_boleto_empresa ON fin_parcela_boleto USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
