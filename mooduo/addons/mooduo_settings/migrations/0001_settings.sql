-- mooduo_settings 0.1.0 — valores de configuração (definições ficam nos settings.yaml dos módulos)
-- company_id NULL = configuração global (vale para todas as empresas do nó).

CREATE TABLE settings_value (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  key              text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$'),
  value            jsonb,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE UNIQUE INDEX settings_value_key ON settings_value (company_id, key) NULLS NOT DISTINCT;

-- Mesma regra dos cadastros: global (NULL) visível a todos; por empresa só para quem acessa a empresa.
ALTER TABLE settings_value ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_value FORCE ROW LEVEL SECURITY;
CREATE POLICY settings_value_company ON settings_value
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
