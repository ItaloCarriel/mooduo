-- Papel da empresa no PIS/COFINS monofásico: revendedor sai com CST 04; fabricante e importador com CST 02 (ou 03).
ALTER TABLE core_company ADD COLUMN IF NOT EXISTS papel_monofasico text;
ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_papel_monofasico_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_papel_monofasico_check
  CHECK (papel_monofasico IS NULL OR papel_monofasico IN ('revendedor', 'fabricante', 'importador'));
