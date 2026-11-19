-- Tributação do NCM e do CEST, por estado. O NCM é tributado por padrão; o CEST (ST, por exemplo) pode ter a dele,
-- com PIS/COFINS diferentes. O produto recebe os valores do NCM e, por cima, os do CEST.
CREATE TABLE fiscal_tributacao (
  id uuid PRIMARY KEY,
  ncm_id uuid REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  cest_id uuid REFERENCES fiscal_cest(id) ON DELETE CASCADE,
  uf text NOT NULL,
  apuracao_icms text CHECK (apuracao_icms IS NULL OR apuracao_icms IN ('st', 'antecipacao')),
  mva_original numeric(9,4),
  mva_4 numeric(9,4),
  mva_7 numeric(9,4),
  mva_12 numeric(9,4),
  CHECK ((ncm_id IS NULL) <> (cest_id IS NULL))
);
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT a.attname AS n, format_type(a.atttypid, a.atttypmod) AS t
             FROM pg_attribute a
            WHERE a.attrelid = 'fiscal_grupo_tributacao'::regclass AND a.attname = ANY(ARRAY['cfop_entrada', 'pis_cst_entrada', 'cofins_cst_entrada', 'pis_percentual_entrada', 'cofins_percentual_entrada', 'ipi_cst_entrada', 'ipi_tipo_aliquota_entrada', 'ipi_percentual_entrada', 'origem_mercadoria', 'cfop_saida', 'pis_cst_saida', 'cofins_cst_saida', 'pis_percentual_saida', 'cofins_percentual_saida', 'ipi_cst_saida', 'ipi_tipo_aliquota_saida', 'icms_aliquota', 'icms_cst_csosn', 'classificacao_fiscal', 'icms_aliquota_credito', 'icms_fecoep_percentual', 'icms_modalidade_bc', 'icms_st_modalidade_bc', 'icms_st_mva_percentual', 'icms_st_aliquota']) LOOP
    EXECUTE format('ALTER TABLE fiscal_tributacao ADD COLUMN IF NOT EXISTS %I %s', r.n, r.t);
  END LOOP;
END $$;
CREATE UNIQUE INDEX fiscal_tributacao_ncm_uf ON fiscal_tributacao (ncm_id, uf) WHERE ncm_id IS NOT NULL;
CREATE UNIQUE INDEX fiscal_tributacao_cest_uf ON fiscal_tributacao (cest_id, uf) WHERE cest_id IS NOT NULL;
ALTER TABLE fiscal_tributacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_tributacao FORCE ROW LEVEL SECURITY;
CREATE POLICY fiscal_tributacao_dono ON fiscal_tributacao
  USING (EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.id = fiscal_tributacao.ncm_id)
      OR EXISTS (SELECT 1 FROM fiscal_cest c WHERE c.id = fiscal_tributacao.cest_id))
  WITH CHECK (EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.id = fiscal_tributacao.ncm_id)
      OR EXISTS (SELECT 1 FROM fiscal_cest c WHERE c.id = fiscal_tributacao.cest_id));
