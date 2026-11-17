-- mooduo_studio 0.1.0 — módulos definidos por dados (manifesto no banco), modelos,
-- campos, visões, ações do servidor, migrações geradas e auditoria.
-- Metadados são globais da instalação (sem empresa); os DADOS dos modelos criados
-- aqui ficam em tabelas próprias com company_id + RLS FORCE, como as do núcleo.

CREATE TABLE studio_module (
  name         text PRIMARY KEY CHECK (name ~ '^mooduo_x_[a-z0-9_]{2,40}$'),
  display_name text NOT NULL,
  summary      text NOT NULL DEFAULT '',
  icon         text NOT NULL DEFAULT 'layers',
  color        text NOT NULL DEFAULT '#0B6B57' CHECK (color ~ '^#[0-9A-Fa-f]{6}$'),
  depends      jsonb NOT NULL DEFAULT '[]',
  application  boolean NOT NULL DEFAULT true,
  version      text NOT NULL DEFAULT '1.0.0',
  created_by   uuid,
  created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE studio_model (
  model       text PRIMARY KEY CHECK (model ~ '^x_[a-z][a-z0-9_]{1,40}$'),
  module      text NOT NULL REFERENCES studio_module(name),
  label       text NOT NULL,
  description text NOT NULL DEFAULT '',
  scope       text NOT NULL CHECK (scope IN ('empresa', 'compartilhavel')),
  sequence    integer NOT NULL DEFAULT 10,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE studio_field (
  id                uuid PRIMARY KEY,
  module            text NOT NULL REFERENCES studio_module(name),
  model             text NOT NULL,
  name              text NOT NULL CHECK (name ~ '^x_[a-z][a-z0-9_]{0,50}$'),
  ttype             text NOT NULL,
  label             text NOT NULL,
  help              text NOT NULL DEFAULT '',
  required          boolean NOT NULL DEFAULT false,
  readonly          boolean NOT NULL DEFAULT false,
  indexed           boolean NOT NULL DEFAULT false,
  default_value     jsonb,
  company_dependent boolean NOT NULL DEFAULT false,
  selection         jsonb NOT NULL DEFAULT '[]',
  relation          text,
  inverse           text,
  related           text,
  compute           text,
  depends           jsonb NOT NULL DEFAULT '[]',
  store             boolean NOT NULL DEFAULT true,
  sequence          integer NOT NULL DEFAULT 100,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model, name)
);

CREATE TABLE studio_view (
  id             uuid PRIMARY KEY,
  module         text NOT NULL REFERENCES studio_module(name),
  xml_id         text NOT NULL UNIQUE,
  name           text NOT NULL,
  model          text NOT NULL,
  vtype          text NOT NULL CHECK (vtype IN ('form', 'list', 'kanban', 'search')),
  inherit_xml_id text,
  priority       integer NOT NULL DEFAULT 16,
  arch           text NOT NULL,
  active         boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE studio_action (
  id             uuid PRIMARY KEY,
  module         text NOT NULL REFERENCES studio_module(name),
  name           text NOT NULL,
  model          text NOT NULL,
  kind           text NOT NULL CHECK (kind IN ('atualizar', 'criar', 'codigo', 'enviar')),
  target_model   text,
  assignments    jsonb NOT NULL DEFAULT '[]',   -- [{campo, tipo: valor|expressao, valor}]
  code           text,
  binding        boolean NOT NULL DEFAULT true,  -- aparece no menu "Ação"
  trigger        text NOT NULL DEFAULT 'manual'
                 CHECK (trigger IN ('manual', 'ao_criar', 'ao_alterar', 'ao_arquivar')),
  trigger_fields jsonb NOT NULL DEFAULT '[]',
  domain         jsonb NOT NULL DEFAULT '[]',   -- filtro tipado: [["campo","op",valor], ...]
  active         boolean NOT NULL DEFAULT true,
  sequence       integer NOT NULL DEFAULT 10,
  created_at     timestamptz NOT NULL DEFAULT now()
);

-- Cada mudança de esquema feita pelo Studio vira uma migração registrada (sobe/desce).
CREATE TABLE studio_migration (
  id          bigserial PRIMARY KEY,
  module      text NOT NULL,
  description text NOT NULL,
  up_sql      text NOT NULL,
  down_sql    text NOT NULL DEFAULT '',
  direction   text NOT NULL DEFAULT 'up' CHECK (direction IN ('up', 'down')),
  applied_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE studio_audit (
  id        bigserial PRIMARY KEY,
  at        timestamptz NOT NULL DEFAULT now(),
  user_id   uuid,
  user_name text,
  action    text NOT NULL,
  target    text NOT NULL,
  detail    jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX studio_audit_at ON studio_audit (at DESC);

-- Geração dos metadados: cada processo recarrega quando o número muda.
CREATE TABLE studio_generation (
  id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  n  bigint NOT NULL DEFAULT 0
);
INSERT INTO studio_generation (id, n) VALUES (1, 0);
