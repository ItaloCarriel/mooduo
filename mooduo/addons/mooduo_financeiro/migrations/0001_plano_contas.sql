-- mooduo_financeiro 0.1.0 — Plano de contas e grupo de contas (account.account / account.group).
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE fin_grupo_conta (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  prefixo_inicial text,
  prefixo_final text,
  grupo_pai_id uuid,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz
);
CREATE INDEX fin_grupo_conta_company ON fin_grupo_conta (company_id);
CREATE INDEX fin_grupo_conta_pai ON fin_grupo_conta (grupo_pai_id);
ALTER TABLE fin_grupo_conta ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_grupo_conta FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_grupo_conta_visibilidade ON fin_grupo_conta
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'fin.grupo_conta'
                    AND c.record_id = fin_grupo_conta.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE fin_grupo_conta
  ADD CONSTRAINT fin_grupo_conta_pai_fk FOREIGN KEY (grupo_pai_id) REFERENCES fin_grupo_conta(id);

CREATE TABLE fin_conta (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  codigo text NOT NULL,
  nome text NOT NULL,
  tipo text NOT NULL,
  conciliavel boolean NOT NULL DEFAULT false,
  obsoleta boolean NOT NULL DEFAULT false,
  nao_comercial boolean NOT NULL DEFAULT false,
  observacao text,
  grupo_id uuid REFERENCES fin_grupo_conta(id),
  grupo_interno text,
  traz_saldo_inicial boolean NOT NULL DEFAULT false,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  CONSTRAINT fin_conta_tipo_check CHECK (tipo IN (
    'asset_receivable', 'asset_cash', 'asset_current', 'asset_non_current', 'asset_prepayments', 'asset_fixed',
    'liability_payable', 'liability_credit_card', 'liability_current', 'liability_non_current',
    'equity', 'equity_unaffected', 'income', 'income_other', 'expense', 'expense_depreciation',
    'expense_direct_cost', 'off_balance')),
  CONSTRAINT fin_conta_grupo_interno_check CHECK (
    grupo_interno IS NULL OR grupo_interno IN ('ativo', 'passivo', 'patrimonio', 'receita', 'despesa', 'fora')),
  UNIQUE NULLS NOT DISTINCT (company_id, codigo)
);
CREATE INDEX fin_conta_company ON fin_conta (company_id);
CREATE INDEX fin_conta_grupo ON fin_conta (grupo_id);
ALTER TABLE fin_conta ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_conta FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_conta_visibilidade ON fin_conta
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'fin.conta'
                    AND c.record_id = fin_conta.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
