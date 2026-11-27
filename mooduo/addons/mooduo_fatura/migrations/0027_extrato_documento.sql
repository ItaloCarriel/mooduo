-- Extrato importado de arquivo (OFX/CSV), no mesmo papel do account.bank.statement.
-- A linha da API continua exigindo conexão; a linha de arquivo aponta para o extrato.

CREATE TABLE fin_extrato (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  conta_bancaria_id uuid NOT NULL REFERENCES fin_conta_bancaria(id),
  nome text NOT NULL,
  formato text NOT NULL CHECK (formato IN ('ofx', 'csv')),
  data_inicio date,
  data_fim date,
  saldo_inicial numeric(16,2),
  saldo_final numeric(16,2),
  arquivo_nome text,
  conta_arquivo text,
  estado text NOT NULL DEFAULT 'aberto' CHECK (estado IN ('aberto', 'conciliado'))
);

ALTER TABLE fin_extrato_bancario ALTER COLUMN conexao_id DROP NOT NULL;
ALTER TABLE fin_extrato_bancario ADD COLUMN extrato_id uuid REFERENCES fin_extrato(id);
ALTER TABLE fin_extrato_bancario ADD COLUMN parceiro_id uuid REFERENCES core_parceiro(id);
ALTER TABLE fin_extrato_bancario ADD CONSTRAINT fin_extrato_bancario_origem
  CHECK (conexao_id IS NOT NULL OR extrato_id IS NOT NULL);

CREATE UNIQUE INDEX fin_extrato_arquivo_unq
  ON fin_extrato_bancario (company_id, conta_bancaria_id, identificador_externo)
  WHERE conexao_id IS NULL;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fin_extrato'] LOOP
    EXECUTE format('ALTER TABLE %I ADD COLUMN origin_node_id uuid', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN version bigint NOT NULL DEFAULT 1', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN cloud_version bigint', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN hlc text NOT NULL DEFAULT ''''', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN sync_status sync_status NOT NULL DEFAULT ''pending''', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN local_created_at timestamptz NOT NULL DEFAULT now()', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN local_updated_at timestamptz NOT NULL DEFAULT now()', t);
    EXECUTE format('ALTER TABLE %I ADD COLUMN cloud_synced_at timestamptz', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_empresa', t);
  END LOOP;
END $$;
