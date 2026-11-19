-- MVA do grupo de tributação: base da antecipação (AT) e do ICMS ST apurados na entrada.
ALTER TABLE fiscal_grupo_tributacao ADD COLUMN IF NOT EXISTS mva_percentual numeric(9,4);
