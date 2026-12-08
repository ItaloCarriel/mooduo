-- mooduo_financeiro 0.2.0 — Regras contábeis: conta de débito e de crédito de cada movimentação, por empresa.
-- Só a estrutura. Os dados (regras de cada empresa, contas que faltam no plano e contas dos tipos de produto) são
-- gravados por regras_contabeis.garantir() na subida do sistema, ao criar uma empresa e ao aplicar o plano padrão,
-- sempre de forma idempotente: não repete e não sobrescreve o que o contador ajustou.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS fin_regra_contabil (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  codigo           text NOT NULL,
  grupo            text,
  nome             text NOT NULL,
  regime           text NOT NULL DEFAULT 'todos',
  conta_debito_id  uuid REFERENCES fin_conta(id),
  conta_credito_id uuid REFERENCES fin_conta(id),
  lancamento       text NOT NULL DEFAULT 'configurada',
  justificativa    text,
  ordem            integer NOT NULL DEFAULT 0,
  ativo            boolean NOT NULL DEFAULT true,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz,
  CONSTRAINT fin_regra_contabil_regime_check CHECK (regime IN ('todos', 'simples', 'normal')),
  CONSTRAINT fin_regra_contabil_lancamento_check CHECK (lancamento IN ('automatico', 'configurada'))
);
CREATE INDEX IF NOT EXISTS fin_regra_contabil_company ON fin_regra_contabil (company_id);
CREATE UNIQUE INDEX IF NOT EXISTS fin_regra_contabil_codigo
  ON fin_regra_contabil (company_id, codigo, regime) WHERE deleted_at IS NULL;
ALTER TABLE fin_regra_contabil ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_regra_contabil FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_regra_contabil_empresa ON fin_regra_contabil;
CREATE POLICY fin_regra_contabil_empresa ON fin_regra_contabil
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
