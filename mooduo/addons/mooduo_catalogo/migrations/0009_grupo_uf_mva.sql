-- O grupo vale para uma UF (RO, AC…); o MVA fica em cada NCM/CEST do grupo, por alíquota interestadual.
ALTER TABLE fiscal_grupo_tributacao ADD COLUMN IF NOT EXISTS uf text;
ALTER TABLE catalogo_grupo_vinculo ADD COLUMN IF NOT EXISTS mva_original numeric(9,4);
ALTER TABLE catalogo_grupo_vinculo ADD COLUMN IF NOT EXISTS mva_4 numeric(9,4);
ALTER TABLE catalogo_grupo_vinculo ADD COLUMN IF NOT EXISTS mva_7 numeric(9,4);
ALTER TABLE catalogo_grupo_vinculo ADD COLUMN IF NOT EXISTS mva_12 numeric(9,4);
