-- IBS é estadual e municipal: alíquota e redução por estado e por município (CBS, federal, fica no NCM).
CREATE TABLE fiscal_ibs_uf (
  id uuid PRIMARY KEY,
  ncm_id uuid NOT NULL REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  uf text NOT NULL,
  aliquota numeric(9,4),
  reducao numeric(9,4)
);
CREATE UNIQUE INDEX fiscal_ibs_uf_ncm_uf ON fiscal_ibs_uf (ncm_id, uf);
CREATE TABLE fiscal_ibs_municipio (
  id uuid PRIMARY KEY,
  ncm_id uuid NOT NULL REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  cidade_id uuid NOT NULL REFERENCES clientes_cidade(id),
  aliquota numeric(9,4),
  reducao numeric(9,4)
);
CREATE UNIQUE INDEX fiscal_ibs_municipio_ncm_cidade ON fiscal_ibs_municipio (ncm_id, cidade_id);
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fiscal_ibs_uf', 'fiscal_ibs_municipio'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.id = %I.ncm_id)) '
                   'WITH CHECK (EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.id = %I.ncm_id))', t || '_ncm', t, t, t);
  END LOOP;
END $$;
ALTER TABLE fiscal_ncm DROP COLUMN IF EXISTS ibs_uf_percentual;
ALTER TABLE fiscal_ncm DROP COLUMN IF EXISTS ibs_uf_reducao_percentual;
ALTER TABLE fiscal_ncm DROP COLUMN IF EXISTS ibs_municipio_percentual;
ALTER TABLE fiscal_ncm DROP COLUMN IF EXISTS ibs_municipio_reducao_percentual;
