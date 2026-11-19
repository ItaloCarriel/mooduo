-- Reforma tributária no NCM: CBS (federal), IBS estadual e IBS municipal. Só cadastro, por enquanto.
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_cbs_cst text;
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_cbs_classe_tributaria text CHECK (ibs_cbs_classe_tributaria IS NULL OR ibs_cbs_classe_tributaria ~ '^[0-9]{6}$');
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS cbs_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS cbs_reducao_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_uf_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_uf_reducao_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_municipio_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_municipio_reducao_percentual numeric(9,4);
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_observacao text;
