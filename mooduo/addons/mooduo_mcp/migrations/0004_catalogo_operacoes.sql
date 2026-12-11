ALTER TABLE mcp_conexao ADD COLUMN operacoes text[] NOT NULL DEFAULT ARRAY['search']::text[];
ALTER TABLE mcp_conexao ADD CONSTRAINT mcp_conexao_operacoes_validas CHECK (
    cardinality(operacoes) BETWEEN 1 AND 4
    AND operacoes <@ ARRAY['search','read','create','write']::text[]
    AND array_position(operacoes,NULL) IS NULL
);

CREATE TABLE mcp_produto_proposta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    operacao text NOT NULL CHECK (operacao IN ('create','write')),
    produto_id uuid,
    versao integer,
    antes jsonb NOT NULL,
    valores jsonb NOT NULL,
    categoria_preco boolean NOT NULL DEFAULT false,
    estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','aprovada','rejeitada')),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '30 minutes'),
    decidida_em timestamptz,
    decidida_por uuid REFERENCES core_user(id) ON DELETE SET NULL
);
CREATE INDEX mcp_produto_proposta_empresa ON mcp_produto_proposta (company_id, estado, expira_em);
ALTER TABLE mcp_produto_proposta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_produto_proposta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_produto_proposta_empresa ON mcp_produto_proposta
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

ALTER TABLE mcp_oauth_codigo ADD COLUMN operacoes text[] NOT NULL DEFAULT ARRAY['search']::text[];
