-- País, estado e cidade (res.country, res.country.state, res.city).
-- Cadastro geral: company_id nulo aparece para todas as empresas.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE clientes_pais (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  codigo text NOT NULL,
  codigo_telefone integer,
  codigo_ibge text,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, codigo)
);
CREATE INDEX clientes_pais_company ON clientes_pais (company_id);
ALTER TABLE clientes_pais ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_pais FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_pais_visibilidade ON clientes_pais
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.pais'
                    AND c.record_id = clientes_pais.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE clientes_estado (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  codigo text NOT NULL,
  pais_id uuid NOT NULL REFERENCES clientes_pais(id),
  codigo_ibge text,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, pais_id, codigo)
);
CREATE INDEX clientes_estado_pais ON clientes_estado (pais_id);
CREATE UNIQUE INDEX clientes_estado_ibge ON clientes_estado (company_id, codigo_ibge)
  NULLS NOT DISTINCT WHERE codigo_ibge IS NOT NULL;
CREATE INDEX clientes_estado_company ON clientes_estado (company_id);
ALTER TABLE clientes_estado ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_estado FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_estado_visibilidade ON clientes_estado
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.estado'
                    AND c.record_id = clientes_estado.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE clientes_cidade (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  pais_id uuid NOT NULL REFERENCES clientes_pais(id),
  estado_id uuid NOT NULL REFERENCES clientes_estado(id),
  codigo_ibge text NOT NULL,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, codigo_ibge)
);
CREATE INDEX clientes_cidade_estado ON clientes_cidade (estado_id);
CREATE INDEX clientes_cidade_pais ON clientes_cidade (pais_id);
CREATE INDEX clientes_cidade_nome ON clientes_cidade (nome);
CREATE INDEX clientes_cidade_company ON clientes_cidade (company_id);
ALTER TABLE clientes_cidade ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_cidade FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_cidade_visibilidade ON clientes_cidade
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.cidade'
                    AND c.record_id = clientes_cidade.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
