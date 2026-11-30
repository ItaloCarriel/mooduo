-- Escrituração SPED. TXT, relatório e cadastro do contabilista ficam no nó: nada disto vai para a outbox.

ALTER TABLE core_company
  ADD COLUMN IF NOT EXISTS escrituracao_obrigada_icms boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS escrituracao_obrigada_contrib boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS escrituracao_perfil text,
  ADD COLUMN IF NOT EXISTS escrituracao_atividade text NOT NULL DEFAULT '1',
  ADD COLUMN IF NOT EXISTS escrituracao_ind_apro_cred text NOT NULL DEFAULT '1',
  ADD COLUMN IF NOT EXISTS escrituracao_incluir_ibs boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS escrituracao_dia_fechamento integer;

ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_escrituracao_perfil_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_escrituracao_perfil_check
  CHECK (escrituracao_perfil IS NULL OR escrituracao_perfil IN ('A', 'B', 'C'));
ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_escrituracao_atividade_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_escrituracao_atividade_check
  CHECK (escrituracao_atividade IN ('0', '1'));
ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_escrituracao_apro_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_escrituracao_apro_check
  CHECK (escrituracao_ind_apro_cred IN ('1', '2'));
ALTER TABLE core_company DROP CONSTRAINT IF EXISTS core_company_escrituracao_dia_check;
ALTER TABLE core_company ADD CONSTRAINT core_company_escrituracao_dia_check
  CHECK (escrituracao_dia_fechamento IS NULL OR escrituracao_dia_fechamento BETWEEN 1 AND 28);

CREATE TABLE IF NOT EXISTS escrituracao_contabilista (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL UNIQUE REFERENCES core_company(id),
  nome            text NOT NULL,
  cpf             text NOT NULL,
  crc             text NOT NULL,
  email           text,
  fone            text,
  cnpj            text,
  cep             text,
  logradouro      text,
  numero          text,
  complemento     text,
  bairro          text,
  municipio_ibge  text
);

CREATE TABLE IF NOT EXISTS escrituracao_geracao (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  tipo            text NOT NULL CHECK (tipo IN ('icms_ipi', 'contribuicoes')),
  dt_ini          date NOT NULL,
  dt_fin          date NOT NULL,
  cod_ver         text NOT NULL,
  guia            text NOT NULL,
  finalidade      text NOT NULL CHECK (finalidade IN ('original', 'retificadora')),
  hash_anterior   text,
  status          text NOT NULL CHECK (status IN ('validando', 'invalido', 'gerado')),
  txt             text,
  sha256          text,
  relatorio       jsonb,
  usuario_id      uuid,
  criado_em       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS escrituracao_geracao_periodo
  ON escrituracao_geracao (company_id, tipo, dt_ini, dt_fin, finalidade);

CREATE TABLE IF NOT EXISTS escrituracao_registro (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  geracao_id  uuid NOT NULL REFERENCES escrituracao_geracao(id) ON DELETE CASCADE,
  bloco       text NOT NULL,
  codigo      text NOT NULL,
  ordem       integer NOT NULL,
  linha       text NOT NULL,
  campos      jsonb
);
CREATE INDEX IF NOT EXISTS escrituracao_registro_ordem ON escrituracao_registro (geracao_id, ordem);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['escrituracao_contabilista', 'escrituracao_geracao', 'escrituracao_registro'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
