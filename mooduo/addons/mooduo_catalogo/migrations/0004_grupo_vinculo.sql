-- O vínculo NCM/CEST → grupo passa a ser uma grade no grupo (CEST traz o NCM dele).
CREATE TABLE catalogo_grupo_vinculo (
  id uuid PRIMARY KEY,
  grupo_id uuid REFERENCES fiscal_grupo_tributacao(id) ON DELETE CASCADE NOT NULL,
  cest_id uuid REFERENCES fiscal_cest(id),
  ncm_id uuid REFERENCES fiscal_ncm(id)
);
CREATE INDEX catalogo_grupo_vinculo_grupo ON catalogo_grupo_vinculo (grupo_id);
CREATE INDEX catalogo_grupo_vinculo_cest ON catalogo_grupo_vinculo (cest_id);
CREATE INDEX catalogo_grupo_vinculo_ncm ON catalogo_grupo_vinculo (ncm_id);
ALTER TABLE catalogo_grupo_vinculo ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_grupo_vinculo FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_grupo_vinculo_grupo ON catalogo_grupo_vinculo
  USING (EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = catalogo_grupo_vinculo.grupo_id))
  WITH CHECK (EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = catalogo_grupo_vinculo.grupo_id));

-- o que já estava ligado pelos campos antigos
INSERT INTO catalogo_grupo_vinculo (id, grupo_id, cest_id, ncm_id)
  SELECT gen_random_uuid(), grupo_tributacao_id, id, ncm_id FROM fiscal_cest WHERE grupo_tributacao_id IS NOT NULL;
INSERT INTO catalogo_grupo_vinculo (id, grupo_id, cest_id, ncm_id)
  SELECT gen_random_uuid(), grupo_tributacao_id, NULL, id FROM fiscal_ncm WHERE grupo_tributacao_id IS NOT NULL;

ALTER TABLE fiscal_ncm DROP COLUMN grupo_tributacao_id;
ALTER TABLE fiscal_cest DROP COLUMN grupo_tributacao_id;
