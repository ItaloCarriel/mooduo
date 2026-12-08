-- Regras contábeis que diferem entre Lucro Presumido (cumulativo) e Lucro Real (não cumulativo).
ALTER TABLE fin_regra_contabil DROP CONSTRAINT IF EXISTS fin_regra_contabil_regime_check;
ALTER TABLE fin_regra_contabil ADD CONSTRAINT fin_regra_contabil_regime_check
  CHECK (regime IN ('todos', 'simples', 'normal', 'presumido', 'real'));
