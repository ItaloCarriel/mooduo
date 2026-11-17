-- Grupo de tributação completo (entrada, saída e adicional), grade de redução por UF e vínculo NCM/CEST → grupo.
ALTER TABLE fiscal_grupo_tributacao
  ADD COLUMN cfop_entrada text,
  ADD COLUMN pis_cst_entrada text,
  ADD COLUMN cofins_cst_entrada text,
  ADD COLUMN pis_percentual_entrada numeric(9,4),
  ADD COLUMN cofins_percentual_entrada numeric(9,4),
  ADD COLUMN ipi_cst_entrada text,
  ADD COLUMN ipi_tipo_aliquota_entrada text,
  ADD COLUMN ipi_percentual_entrada numeric(9,4),
  ADD COLUMN origem_mercadoria text,
  ADD COLUMN cfop_saida text,
  ADD COLUMN pis_cst_saida text,
  ADD COLUMN cofins_cst_saida text,
  ADD COLUMN pis_percentual_saida numeric(9,4),
  ADD COLUMN cofins_percentual_saida numeric(9,4),
  ADD COLUMN ipi_cst_saida text,
  ADD COLUMN ipi_tipo_aliquota_saida text,
  ADD COLUMN icms_aliquota numeric(9,4),
  ADD COLUMN icms_cst_csosn text,
  ADD COLUMN classificacao_fiscal text,
  ADD COLUMN icms_aliquota_credito numeric(9,4),
  ADD COLUMN icms_fecoep_percentual numeric(9,4),
  ADD COLUMN icms_modalidade_bc text,
  ADD COLUMN icms_st_modalidade_bc text,
  ADD COLUMN icms_st_mva_percentual numeric(9,4),
  ADD COLUMN icms_st_aliquota numeric(9,4);

ALTER TABLE fiscal_ncm ADD COLUMN grupo_tributacao_id uuid REFERENCES fiscal_grupo_tributacao(id);
ALTER TABLE fiscal_cest ADD COLUMN grupo_tributacao_id uuid REFERENCES fiscal_grupo_tributacao(id);
CREATE INDEX fiscal_ncm_grupo ON fiscal_ncm (grupo_tributacao_id);
CREATE INDEX fiscal_cest_grupo ON fiscal_cest (grupo_tributacao_id);

CREATE TABLE catalogo_grupo_reducao_uf (
  id uuid PRIMARY KEY,
  grupo_id uuid REFERENCES fiscal_grupo_tributacao(id) ON DELETE CASCADE NOT NULL,
  uf text NOT NULL,
  reducao_icms_percentual numeric(9,4),
  reducao_st_percentual numeric(9,4),
  aplica_consumidor boolean NOT NULL DEFAULT false,
  aplica_contribuinte boolean NOT NULL DEFAULT false,
  aplica_produtor_rural boolean NOT NULL DEFAULT false
);
CREATE INDEX catalogo_grupo_reducao_uf_grupo ON catalogo_grupo_reducao_uf (grupo_id);
ALTER TABLE catalogo_grupo_reducao_uf ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_grupo_reducao_uf FORCE ROW LEVEL SECURITY;
-- a linha segue o grupo: só aparece/grava se o grupo for visível para a empresa
CREATE POLICY catalogo_grupo_reducao_uf_grupo ON catalogo_grupo_reducao_uf
  USING (EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = catalogo_grupo_reducao_uf.grupo_id))
  WITH CHECK (EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = catalogo_grupo_reducao_uf.grupo_id));
