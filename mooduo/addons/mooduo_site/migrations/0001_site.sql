-- Site da empresa: site, páginas, blocos, versões publicadas, modelos do sistema, contatos e imagens.
-- As tabelas de empresa têm RLS por empresa (mooduo_allowed_companies), como o restante do Mooduo.

CREATE TABLE site_site (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL,
  slug            text NOT NULL UNIQUE,
  cor_principal   text NOT NULL DEFAULT '#0062CC',
  cor_apoio       text NOT NULL DEFAULT '#E5F0FC',
  idioma          text NOT NULL DEFAULT 'pt-BR',
  estado          text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'publicado')),
  publicado_em    timestamptz,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX site_site_empresa ON site_site (company_id);

-- Diretório público: o slug do site leva à empresa sem login. Sem RLS: guarda só slug e ids.
CREATE TABLE site_publico (
  slug        text PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE
);

CREATE TABLE site_imagem (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  site_id     uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  nome        text,
  tipo        text NOT NULL DEFAULT 'image/jpeg',
  dados       bytea NOT NULL,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  origin_node_id  uuid,
  version     bigint NOT NULL DEFAULT 1,
  hlc         text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE site_pagina (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  site_id         uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  titulo          text NOT NULL,
  slug            text NOT NULL,
  ordem           integer NOT NULL DEFAULT 10,
  estado          text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'publicada', 'arquivada')),
  seo_titulo      text,
  seo_descricao   text,
  seo_palavras    text,
  seo_imagem_id   uuid REFERENCES site_imagem(id) ON DELETE SET NULL,
  noindex         boolean NOT NULL DEFAULT false,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT site_pagina_slug_unico UNIQUE (site_id, slug)
);

CREATE TABLE site_bloco (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  pagina_id       uuid NOT NULL REFERENCES site_pagina(id) ON DELETE CASCADE,
  ordem           integer NOT NULL DEFAULT 10,
  tipo            text NOT NULL CHECK (tipo IN ('cabecalho', 'texto', 'imagem_texto', 'galeria', 'cards',
                                                'produtos', 'contato', 'mapa_contato', 'rodape')),
  colunas         integer NOT NULL DEFAULT 1 CHECK (colunas BETWEEN 1 AND 4),
  conteudo        jsonb NOT NULL DEFAULT '{}'::jsonb,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX site_bloco_pagina ON site_bloco (pagina_id, ordem);

-- Foto da página no momento da publicação: é o que o público lê (o rascunho nunca aparece).
CREATE TABLE site_pagina_versao (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  site_id         uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  pagina_id       uuid NOT NULL REFERENCES site_pagina(id) ON DELETE CASCADE,
  numero          integer NOT NULL,
  slug            text NOT NULL,
  dados           jsonb NOT NULL,
  publicado_em    timestamptz NOT NULL DEFAULT now(),
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT site_versao_numero UNIQUE (pagina_id, numero)
);

-- Modelos do sistema: globais (sem empresa), copiados para o site da empresa ao aplicar.
CREATE TABLE site_modelo (
  id          uuid PRIMARY KEY,
  codigo      text NOT NULL UNIQUE,
  nome        text NOT NULL,
  segmento    text NOT NULL,
  descricao   text,
  dados       jsonb NOT NULL,
  local_created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE site_contato (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  site_id         uuid NOT NULL REFERENCES site_site(id) ON DELETE CASCADE,
  parceiro_id     uuid REFERENCES core_parceiro(id) ON DELETE SET NULL,
  nome            text NOT NULL,
  contato         text NOT NULL,
  documento       text,
  mensagem        text NOT NULL,
  origem          text,
  aceite_em       timestamptz NOT NULL,
  criado_em       timestamptz NOT NULL DEFAULT now(),
  estado          text NOT NULL DEFAULT 'novo' CHECK (estado IN ('novo', 'lido')),
  resposta_canal  text,
  resposta_estado text NOT NULL DEFAULT 'pendente' CHECK (resposta_estado IN ('pendente', 'enviada', 'falhou', 'sem_canal')),
  resposta_erro   text,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['site_site', 'site_imagem', 'site_pagina', 'site_bloco', 'site_pagina_versao', 'site_contato']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_empresa', t);
  END LOOP;
END $$;
