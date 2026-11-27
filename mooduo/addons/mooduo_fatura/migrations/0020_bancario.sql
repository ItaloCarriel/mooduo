-- Integração bancária: conexão por conta, Pix, webhooks, extrato e conciliação.
-- Segredos e certificados ficam fora do banco; as colunas *_ref apontam para o cofre.

CREATE TABLE fin_conexao_bancaria (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome text NOT NULL,
  conta_bancaria_id uuid NOT NULL REFERENCES fin_conta_bancaria(id),
  provedor text NOT NULL,
  ambiente text NOT NULL DEFAULT 'sandbox' CHECK (ambiente IN ('sandbox', 'producao')),
  status text NOT NULL DEFAULT 'rascunho' CHECK (status IN ('rascunho', 'habilitada', 'bloqueada')),
  client_id text,
  escopos text,
  segredo_ref text,
  certificado_ref text,
  webhook_url text,
  ultima_sincronizacao timestamptz,
  ultima_falha text,
  ativo boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX fin_conexao_bancaria_unq ON fin_conexao_bancaria(company_id, provedor, nome);

CREATE TABLE fin_cobranca_pix (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  conexao_id uuid NOT NULL REFERENCES fin_conexao_bancaria(id),
  parcela_id uuid REFERENCES fin_parcela(id),
  provedor text NOT NULL,
  txid text NOT NULL,
  e2eid text,
  estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'ativa', 'concluida', 'expirada', 'removida', 'erro')),
  valor numeric(16,2) NOT NULL CHECK (valor >= 0),
  pix_copia_cola text,
  payload jsonb,
  expira_em timestamptz,
  confirmado_em timestamptz,
  idempotency_key text NOT NULL,
  ultimo_erro text,
  criado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, provedor, txid),
  UNIQUE (company_id, idempotency_key)
);

CREATE TABLE fin_evento_webhook_bancario (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  conexao_id uuid NOT NULL REFERENCES fin_conexao_bancaria(id),
  provedor text NOT NULL,
  chave_evento text NOT NULL,
  tipo text,
  corpo jsonb NOT NULL,
  hash_corpo text NOT NULL,
  estado text NOT NULL DEFAULT 'recebido' CHECK (estado IN ('recebido', 'processado', 'ignorado', 'erro')),
  tentativas integer NOT NULL DEFAULT 0,
  erro text,
  recebido_em timestamptz NOT NULL DEFAULT now(),
  processado_em timestamptz,
  UNIQUE (company_id, provedor, chave_evento)
);

CREATE TABLE fin_extrato_bancario (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  conexao_id uuid NOT NULL REFERENCES fin_conexao_bancaria(id),
  conta_bancaria_id uuid NOT NULL REFERENCES fin_conta_bancaria(id),
  identificador_externo text NOT NULL,
  data date NOT NULL,
  valor numeric(16,2) NOT NULL,
  tipo text NOT NULL CHECK (tipo IN ('credito', 'debito')),
  descricao text,
  documento text,
  txid text,
  e2eid text,
  saldo numeric(16,2),
  conciliado boolean NOT NULL DEFAULT false,
  movimento_id uuid REFERENCES fin_movimento(id),
  importado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, conexao_id, identificador_externo)
);
CREATE INDEX fin_extrato_bancario_txid ON fin_extrato_bancario(company_id, txid);

CREATE TABLE fin_conciliacao_bancaria (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  extrato_id uuid NOT NULL REFERENCES fin_extrato_bancario(id),
  movimento_id uuid NOT NULL REFERENCES fin_movimento(id),
  estado text NOT NULL DEFAULT 'sugerida' CHECK (estado IN ('sugerida', 'confirmada', 'rejeitada')),
  regra text,
  confianca numeric(5,2) NOT NULL DEFAULT 0 CHECK (confianca >= 0 AND confianca <= 100),
  diferenca numeric(16,2) NOT NULL DEFAULT 0,
  observacao text,
  criado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (extrato_id, movimento_id)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fin_conexao_bancaria', 'fin_cobranca_pix', 'fin_evento_webhook_bancario',
                           'fin_extrato_bancario', 'fin_conciliacao_bancaria'] LOOP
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
