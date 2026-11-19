-- Como o grupo de tributação é apurado na entrada: ICMS ST ou antecipação (AT).
ALTER TABLE fiscal_grupo_tributacao ADD COLUMN IF NOT EXISTS apuracao_icms text
  CHECK (apuracao_icms IS NULL OR apuracao_icms IN ('st', 'antecipacao'));
