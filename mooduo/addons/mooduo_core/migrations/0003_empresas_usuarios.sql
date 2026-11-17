-- mooduo_core 0.3.0 — Configurações Gerais: cadastro completo da empresa (matriz › filiais) e dos usuários.
-- Regime tributário passa a ser o campo editável; o CRT (código da NF-e) é derivado dele.

ALTER TABLE core_company
  ADD COLUMN IF NOT EXISTS regime_tributario   text,
  ADD COLUMN IF NOT EXISTS inscricao_estadual  text CHECK (inscricao_estadual IS NULL OR inscricao_estadual ~ '^([0-9]{2,14}|ISENTO)$'),
  ADD COLUMN IF NOT EXISTS inscricao_municipal text CHECK (inscricao_municipal IS NULL OR inscricao_municipal ~ '^[0-9A-Z./-]{1,20}$'),
  ADD COLUMN IF NOT EXISTS cep                 char(8) CHECK (cep IS NULL OR cep ~ '^[0-9]{8}$'),
  ADD COLUMN IF NOT EXISTS logradouro          text,
  ADD COLUMN IF NOT EXISTS numero              text,
  ADD COLUMN IF NOT EXISTS complemento         text,
  ADD COLUMN IF NOT EXISTS bairro              text,
  ADD COLUMN IF NOT EXISTS municipio           text,
  ADD COLUMN IF NOT EXISTS telefone            text,
  ADD COLUMN IF NOT EXISTS email               text,
  ADD COLUMN IF NOT EXISTS logo                bytea;

UPDATE core_company SET regime_tributario = CASE crt WHEN 1 THEN 'simples' WHEN 2 THEN 'simples_excesso'
                                                     WHEN 4 THEN 'mei' ELSE 'normal' END
 WHERE regime_tributario IS NULL;
UPDATE core_company SET municipio = 'Manaus' WHERE municipio IS NULL AND municipio_ibge = '1302603';

ALTER TABLE core_company ALTER COLUMN regime_tributario SET NOT NULL;
ALTER TABLE core_company ADD CONSTRAINT core_company_regime_tributario_check
  CHECK (regime_tributario IN ('simples', 'simples_excesso', 'normal', 'mei'));
ALTER TABLE core_company ADD CONSTRAINT core_company_uf_check CHECK (uf ~ '^[A-Z]{2}$');
ALTER TABLE core_company ADD CONSTRAINT core_company_municipio_ibge_check CHECK (municipio_ibge ~ '^[0-9]{7}$');

ALTER TABLE core_company DROP COLUMN crt;
ALTER TABLE core_company ADD COLUMN crt smallint GENERATED ALWAYS AS (
  CASE regime_tributario WHEN 'simples' THEN 1 WHEN 'simples_excesso' THEN 2 WHEN 'mei' THEN 4 ELSE 3 END) STORED;

CREATE INDEX IF NOT EXISTS core_company_parent ON core_company (parent_id);
CREATE INDEX IF NOT EXISTS core_user_company_company ON core_user_company (company_id);
