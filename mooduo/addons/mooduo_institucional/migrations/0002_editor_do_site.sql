-- mooduo_institucional 0.2.0: editor do site. Tema (cores, fonte, cantos) no cadastro de dados públicos e as páginas do
-- site, com o conteúdo em blocos (JSON). Só cria coluna e tabela novas. Reverso em migrations_reverso/0002_reverso.sql.
--
-- O que o banco garante (o ORM dá a mensagem amigável antes):
--   * uma página inicial ativa por empresa e um caminho ativo por página;
--   * o caminho tem um segmento (``/`` ou ``/planos``), minúsculo, sem barra extra;
--   * tema e blocos têm o formato certo (objeto e lista);
--   * páginas são arquivadas (ativo = false), não apagadas.

ALTER TABLE inst_dados ADD COLUMN tema jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE inst_dados ADD CONSTRAINT inst_dados_tema_objeto CHECK (jsonb_typeof(tema) = 'object');

CREATE TABLE inst_pagina (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL,
  caminho         text NOT NULL CHECK (caminho ~ '^(/|/[a-z][a-z0-9]*(-[a-z0-9]+)*)$'),
  inicial         boolean NOT NULL DEFAULT false,
  no_menu         boolean NOT NULL DEFAULT false,
  ordem           integer NOT NULL DEFAULT 10,
  ativo           boolean NOT NULL DEFAULT true,
  titulo_seo      text,
  descricao_seo   text,
  modelo_codigo   text,
  blocos          jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(blocos) = 'array'),
  criado_em       timestamptz NOT NULL DEFAULT now(),
  atualizado_em   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX inst_pagina_caminho_ativo ON inst_pagina (company_id, caminho) WHERE ativo;
CREATE UNIQUE INDEX inst_pagina_inicial_ativa ON inst_pagina (company_id) WHERE inicial AND ativo;

-- RLS por empresa: mesma política das tabelas transacionais.
ALTER TABLE inst_pagina ENABLE ROW LEVEL SECURITY;
ALTER TABLE inst_pagina FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS inst_pagina_company ON inst_pagina;
CREATE POLICY inst_pagina_company ON inst_pagina
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
