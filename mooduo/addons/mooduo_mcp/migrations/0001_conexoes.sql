CREATE TABLE mcp_conexao (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
    nome text NOT NULL CHECK (length(nome) BETWEEN 2 AND 80),
    segredo_digest text NOT NULL UNIQUE CHECK (segredo_digest ~ '^[a-f0-9]{64}$'),
    escopo text NOT NULL CHECK (escopo IN ('produtos.ler')),
    criado_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL,
    revogado_em timestamptz
);
CREATE INDEX mcp_conexao_empresa ON mcp_conexao (company_id, criado_em DESC);
ALTER TABLE mcp_conexao ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_conexao FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_conexao_empresa_policy ON mcp_conexao
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
