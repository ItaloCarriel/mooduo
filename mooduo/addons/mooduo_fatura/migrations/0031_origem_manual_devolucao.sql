-- Tributação e documento de origem informados na tela de emissão da NF-e de devolução
-- (lançamento manual sem XML/NF-e vinculada). Não altera migrações anteriores.

ALTER TABLE fin_movimento
  ADD COLUMN IF NOT EXISTS origem_modelo text,
  ADD COLUMN IF NOT EXISTS origem_serie text,
  ADD COLUMN IF NOT EXISTS origem_numero text,
  ADD COLUMN IF NOT EXISTS origem_emissao date,
  ADD COLUMN IF NOT EXISTS origem_cnpj text,
  ADD COLUMN IF NOT EXISTS origem_uf text;

ALTER TABLE fin_movimento_linha
  ADD COLUMN IF NOT EXISTS origem_cnpj text,
  ADD COLUMN IF NOT EXISTS origem_uf text,
  ADD COLUMN IF NOT EXISTS origem_cfop text,
  ADD COLUMN IF NOT EXISTS origem_cst text,
  ADD COLUMN IF NOT EXISTS origem_qtd numeric(16,4),
  ADD COLUMN IF NOT EXISTS origem_icms_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_icms_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_icms_valor numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_icms_st_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_icms_st_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_mva numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_icms_st_valor numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_ipi_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_ipi_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_ipi_valor numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_pis_cst text,
  ADD COLUMN IF NOT EXISTS origem_pis_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_pis_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_pis_valor numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_cofins_cst text,
  ADD COLUMN IF NOT EXISTS origem_cofins_base numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_cofins_aliquota numeric(7,4) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_cofins_valor numeric(16,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS origem_manual boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN fin_movimento.origem_cnpj IS
  'CNPJ do emitente da NF de origem (refNF) quando a devolução não tem chave de acesso de 44 dígitos.';
COMMENT ON COLUMN fin_movimento_linha.origem_manual IS
  'True quando a tributação/documento de origem foi informado na tela de emissão (lançamento manual).';
