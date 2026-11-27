-- O cadastro da empresa separa Lucro Presumido e Lucro Real.
-- O valor antigo "normal" continua válido até alguém escolher um dos dois.

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_regime_tributario_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_regime_tributario_check
  CHECK (regime_tributario IN ('simples', 'simples_excesso', 'normal', 'presumido', 'real', 'mei'));
