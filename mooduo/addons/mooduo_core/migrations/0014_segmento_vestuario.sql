-- Novo segmento da empresa: vestuário (loja de roupas).
-- Só a empresa com este segmento vê o app Loja de roupas. Os valores antigos continuam válidos.
-- A restrição nasceu sem nome em 0001_core.sql; o PostgreSQL a chamou de core_company_segmento_check.

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_segmento_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_segmento_check
  CHECK (segmento IN ('varejo', 'restaurante', 'servicos', 'vestuario'));
