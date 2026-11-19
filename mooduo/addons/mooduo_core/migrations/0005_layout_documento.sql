-- Layout de documentos da empresa (cabeçalho e cores dos relatórios).
-- NULL = a filial ainda não escolheu: usa o da matriz, ou o padrão do Mooduo.

ALTER TABLE core_company
  ADD COLUMN IF NOT EXISTS report_layout text,
  ADD COLUMN IF NOT EXISTS report_cor_primaria text,
  ADD COLUMN IF NOT EXISTS report_cor_secundaria text,
  ADD COLUMN IF NOT EXISTS report_slogan text,
  ADD COLUMN IF NOT EXISTS report_rodape text;

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_report_layout_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_report_layout_check
  CHECK (report_layout IS NULL OR report_layout IN ('light', 'boxed', 'bold', 'striped', 'bubble', 'wave', 'folder'));

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_report_cor_primaria_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_report_cor_primaria_check
  CHECK (report_cor_primaria IS NULL OR report_cor_primaria ~ '^#[0-9a-f]{6}$');

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_report_cor_secundaria_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_report_cor_secundaria_check
  CHECK (report_cor_secundaria IS NULL OR report_cor_secundaria ~ '^#[0-9a-f]{6}$');
