CREATE TABLE mcp_oauth_codigo (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
    digest text NOT NULL UNIQUE,
    cliente text NOT NULL,
    retorno text NOT NULL,
    recurso text NOT NULL,
    desafio text NOT NULL,
    expira_em timestamptz NOT NULL,
    usado_em timestamptz
);
CREATE INDEX mcp_oauth_codigo_limpeza ON mcp_oauth_codigo (company_id, expira_em);

CREATE TABLE mcp_oauth_renovacao (
    conexao_id uuid PRIMARY KEY REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    digest text NOT NULL UNIQUE,
    cliente text NOT NULL,
    recurso text NOT NULL,
    expira_em timestamptz NOT NULL
);
ALTER TABLE mcp_oauth_codigo ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_oauth_codigo FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_oauth_codigo_empresa ON mcp_oauth_codigo
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
ALTER TABLE mcp_oauth_renovacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_oauth_renovacao FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_oauth_renovacao_empresa ON mcp_oauth_renovacao
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
