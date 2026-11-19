-- PIS, COFINS e IPI são tributos federais (lei própria): ficam no NCM e no CEST, sem estado.
-- Os valores que estavam nas linhas por estado são levados para cá na subida (fiscal_dados.migrar_federais).
DO $$
DECLARE r record; t text;
BEGIN
  FOR r IN SELECT a.attname AS n, format_type(a.atttypid, a.atttypmod) AS ty
             FROM pg_attribute a
            WHERE a.attrelid = 'fiscal_grupo_tributacao'::regclass AND a.attname = ANY(ARRAY['pis_cst_entrada', 'cofins_cst_entrada', 'pis_percentual_entrada', 'cofins_percentual_entrada', 'ipi_cst_entrada', 'ipi_tipo_aliquota_entrada', 'ipi_percentual_entrada', 'pis_cst_saida', 'cofins_cst_saida', 'pis_percentual_saida', 'cofins_percentual_saida', 'ipi_cst_saida', 'ipi_tipo_aliquota_saida']) LOOP
    FOREACH t IN ARRAY ARRAY['fiscal_ncm', 'fiscal_cest'] LOOP
      EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS %I %s', t, r.n, r.ty);
    END LOOP;
  END LOOP;
END $$;
