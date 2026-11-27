-- mooduo_website 0.1.0 — site da empresa: rascunho no nó, versão publicada imutável, endereço público.
-- site_endereco não tem RLS de propósito: só guarda a chave (subdomínio ou domínio) para achar a empresa
-- antes de abrir o ambiente. O conteúdo continua nas tabelas com RLS.

CREATE TABLE site_site (
  id                   uuid PRIMARY KEY,
  company_id           uuid NOT NULL UNIQUE REFERENCES core_company(id),
  nome                 text NOT NULL,
  segmento             text NOT NULL,
  modelo_codigo        text NOT NULL,
  tema                 jsonb NOT NULL DEFAULT '{}',
  cabecalho            jsonb NOT NULL DEFAULT '[]',
  rodape               jsonb NOT NULL DEFAULT '[]',
  publicado_tema       jsonb NOT NULL DEFAULT '{}',
  publicado_cabecalho  jsonb NOT NULL DEFAULT '[]',
  publicado_rodape     jsonb NOT NULL DEFAULT '[]',
  subdominio           text NOT NULL,
  dominio_personalizado text,
  dominio_status       text NOT NULL DEFAULT 'pendente'
                       CHECK (dominio_status IN ('pendente','verificado','erro')),
  dominio_token        text,
  no_ar                boolean NOT NULL DEFAULT false,
  homepage_id          uuid,
  origin_node_id       uuid,
  version              bigint NOT NULL DEFAULT 1,
  cloud_version        bigint,
  hlc                  text NOT NULL,
  sync_status          sync_status NOT NULL DEFAULT 'pending',
  local_created_at     timestamptz NOT NULL DEFAULT now(),
  local_updated_at     timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at      timestamptz
);

CREATE TABLE site_pagina (
  id                   uuid PRIMARY KEY,
  company_id           uuid NOT NULL REFERENCES core_company(id),
  site_id              uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  parent_id            uuid REFERENCES site_pagina(id),
  nome                 text NOT NULL,
  slug                 text NOT NULL DEFAULT '',
  caminho              text NOT NULL,
  eh_inicio            boolean NOT NULL DEFAULT false,
  origem               text NOT NULL DEFAULT 'usuario',
  titulo_seo           text,
  descricao_seo        text,
  palavras_chave       text,
  indexar              boolean NOT NULL DEFAULT true,
  ordem                integer NOT NULL DEFAULT 10,
  rascunho             jsonb NOT NULL DEFAULT '[]',
  rascunho_em          timestamptz,
  publicado_versao_id  uuid,
  ativo                boolean NOT NULL DEFAULT true,
  origin_node_id       uuid,
  version              bigint NOT NULL DEFAULT 1,
  cloud_version        bigint,
  hlc                  text NOT NULL,
  sync_status          sync_status NOT NULL DEFAULT 'pending',
  local_created_at     timestamptz NOT NULL DEFAULT now(),
  local_updated_at     timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at      timestamptz,
  UNIQUE (site_id, caminho),
  CHECK (slug = '' OR slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  CHECK (caminho = '/' OR caminho ~ '^(/[a-z0-9]+(-[a-z0-9]+)*)+$'),
  CHECK (parent_id IS DISTINCT FROM id),
  CHECK (eh_inicio = false OR caminho = '/')
);
CREATE UNIQUE INDEX site_pagina_inicio ON site_pagina (site_id) WHERE eh_inicio;
CREATE INDEX site_pagina_pai ON site_pagina (parent_id);

ALTER TABLE site_site
  ADD CONSTRAINT site_site_homepage_fk FOREIGN KEY (homepage_id) REFERENCES site_pagina(id);

CREATE TABLE site_menu (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  parent_id   uuid REFERENCES site_menu(id),
  pagina_id   uuid REFERENCES site_pagina(id) ON DELETE CASCADE,
  rotulo      text NOT NULL,
  url         text NOT NULL DEFAULT '/',
  ordem       integer NOT NULL DEFAULT 10,
  ativo       boolean NOT NULL DEFAULT true,
  CHECK (parent_id IS DISTINCT FROM id)
);
CREATE INDEX site_menu_site ON site_menu (site_id, ordem);

CREATE TABLE site_versao (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  site_id         uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  pagina_id       uuid NOT NULL REFERENCES site_pagina(id) ON DELETE CASCADE,
  numero          integer NOT NULL,
  arvore          jsonb NOT NULL,
  tema            jsonb NOT NULL,
  cabecalho       jsonb NOT NULL,
  rodape          jsonb NOT NULL,
  caminho         text NOT NULL,
  titulo_seo      text,
  descricao_seo   text,
  palavras_chave  text,
  motivo          text NOT NULL CHECK (motivo IN ('publicar','reverter')),
  criado_em       timestamptz NOT NULL DEFAULT now(),
  criado_por      uuid,
  UNIQUE (pagina_id, numero)
);
CREATE INDEX site_versao_pagina ON site_versao (pagina_id, numero DESC);

ALTER TABLE site_pagina
  ADD CONSTRAINT site_pagina_versao_fk FOREIGN KEY (publicado_versao_id) REFERENCES site_versao(id);

CREATE TABLE site_redirecionamento (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  site_id        uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  pagina_id      uuid REFERENCES site_pagina(id) ON DELETE CASCADE,
  caminho_antigo text NOT NULL,
  caminho_novo   text NOT NULL,
  UNIQUE (site_id, caminho_antigo)
);

CREATE TABLE site_midia (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  nome        text NOT NULL,
  mime        text NOT NULL,
  bytes       integer NOT NULL,
  largura     integer,
  altura      integer,
  sha256      text NOT NULL,
  chave       text NOT NULL,
  criado_em   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX site_midia_site ON site_midia (site_id);

CREATE TABLE site_envio (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  pagina_id   uuid REFERENCES site_pagina(id) ON DELETE SET NULL,
  bloco_id    uuid NOT NULL,
  nome        text NOT NULL,
  email       text,
  mensagem    text NOT NULL,
  ip          text,
  criado_em   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX site_envio_site ON site_envio (site_id, criado_em DESC);

CREATE TABLE site_endereco (
  chave       text PRIMARY KEY,
  tipo        text NOT NULL CHECK (tipo IN ('subdominio','dominio')),
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE
);
CREATE INDEX site_endereco_site ON site_endereco (site_id);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['site_site','site_pagina','site_menu','site_versao','site_redirecionamento','site_midia','site_envio'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
