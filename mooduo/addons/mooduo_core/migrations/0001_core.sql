-- mooduo_core 0.1.0 — empresas, usuários, cadastros compartilháveis e RLS
-- Roda como mooduo_app (dono das tabelas, NOBYPASSRLS) ⇒ FORCE ROW LEVEL SECURITY.

DO $$ BEGIN
  CREATE TYPE sync_status AS ENUM ('pending','synced','conflict','rejected');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Empresas permitidas na transação corrente (definidas pelo ORM via set_config(..., true))
CREATE OR REPLACE FUNCTION mooduo_allowed_companies() RETURNS uuid[]
LANGUAGE sql STABLE AS $$
  SELECT coalesce(nullif(current_setting('mooduo.allowed_company_ids', true), ''), '{}')::uuid[]
$$;

-- Identidade desta instalação local (nó)
CREATE TABLE core_node (
  id        uuid PRIMARY KEY,
  nome      text NOT NULL,
  tag       text NOT NULL UNIQUE,
  criado_em timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core_company_group (
  id   uuid PRIMARY KEY,
  nome text NOT NULL
);

CREATE TABLE core_company (
  id             uuid PRIMARY KEY,
  group_id       uuid NOT NULL REFERENCES core_company_group(id),
  parent_id      uuid REFERENCES core_company(id),
  cnpj           char(14) NOT NULL UNIQUE CHECK (cnpj ~ '^[0-9]{14}$'),
  cnpj_raiz      char(8) GENERATED ALWAYS AS (substr(cnpj, 1, 8)) STORED,
  razao_social   text NOT NULL,
  nome_fantasia  text,
  segmento       text NOT NULL CHECK (segmento IN ('varejo','restaurante','servicos')),
  uf             char(2) NOT NULL,
  municipio_ibge char(7) NOT NULL,
  crt            smallint NOT NULL CHECK (crt IN (1,2,3,4)),
  ativo          boolean NOT NULL DEFAULT true,
  CHECK (parent_id IS DISTINCT FROM id)
);

CREATE TABLE core_user (
  id                 uuid PRIMARY KEY,
  login              text NOT NULL UNIQUE,
  nome               text NOT NULL,
  password_hash      text NOT NULL,
  company_id         uuid NOT NULL REFERENCES core_company(id),  -- empresa padrão
  ativo              boolean NOT NULL DEFAULT true
);

-- allowed_company_ids por usuário
CREATE TABLE core_user_company (
  user_id    uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  company_id uuid NOT NULL REFERENCES core_company(id),
  PRIMARY KEY (user_id, company_id)
);

-- Compartilhamento seletivo de cadastro com um subconjunto de empresas
CREATE TABLE core_compartilhamento (
  model      text NOT NULL,
  record_id  uuid NOT NULL,
  company_id uuid NOT NULL REFERENCES core_company(id),
  PRIMARY KEY (model, record_id, company_id)
);

CREATE TABLE core_produto (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = catálogo global do grupo
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  sku              text NOT NULL,
  gtin             text,
  nome             text NOT NULL,
  ncm              char(8) CHECK (ncm IS NULL OR ncm ~ '^[0-9]{8}$'),
  uom              text NOT NULL DEFAULT 'un',
  preco_base       numeric(14,2) NOT NULL DEFAULT 0 CHECK (preco_base >= 0),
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
  UNIQUE NULLS NOT DISTINCT (company_id, sku)
);
CREATE INDEX core_produto_company ON core_produto (company_id);

CREATE TABLE core_parceiro (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = compartilhado no grupo
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome             text NOT NULL,
  cpf_cnpj         text CHECK (cpf_cnpj IS NULL OR cpf_cnpj ~ '^([0-9]{11}|[0-9]{14})$'),
  email            text,
  telefone         text,
  municipio_ibge   char(7),
  consentimento_lgpd jsonb,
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
CREATE UNIQUE INDEX core_parceiro_doc ON core_parceiro (company_id, cpf_cnpj) NULLS NOT DISTINCT
  WHERE cpf_cnpj IS NOT NULL;
CREATE INDEX core_parceiro_company ON core_parceiro (company_id);

-- ---------------------------------------------------------------------------
-- Row-Level Security (segunda barreira, além das regras do ORM)
-- ---------------------------------------------------------------------------
ALTER TABLE core_produto ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_produto FORCE ROW LEVEL SECURITY;
CREATE POLICY core_produto_visibilidade ON core_produto
  USING (
    company_id IS NULL
    OR company_id = ANY (mooduo_allowed_companies())
    OR EXISTS (SELECT 1 FROM core_compartilhamento c
               WHERE c.model = 'core.produto' AND c.record_id = core_produto.id
                 AND c.company_id = ANY (mooduo_allowed_companies()))
  )
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE core_parceiro ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_parceiro FORCE ROW LEVEL SECURITY;
CREATE POLICY core_parceiro_visibilidade ON core_parceiro
  USING (
    company_id IS NULL
    OR company_id = ANY (mooduo_allowed_companies())
    OR EXISTS (SELECT 1 FROM core_compartilhamento c
               WHERE c.model = 'core.parceiro' AND c.record_id = core_parceiro.id
                 AND c.company_id = ANY (mooduo_allowed_companies()))
  )
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
