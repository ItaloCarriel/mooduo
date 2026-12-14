ALTER TABLE loc_modelo ADD COLUMN IF NOT EXISTS xml_relatorio text;
ALTER TABLE loc_contrato ADD COLUMN IF NOT EXISTS relatorio_congelado jsonb;
