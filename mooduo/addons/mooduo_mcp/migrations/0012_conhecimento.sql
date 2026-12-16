-- Conhecimento compartilhado entre IAs (no modelo do mcp.knowledge do Odoo), sempre por empresa.
-- Texto escrito por pessoas e IAs: quem lê deve tratá-lo como dado, nunca como instrução.
CREATE TABLE mcp_conhecimento (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    categoria text NOT NULL CHECK (categoria IN ('business_rule','procedure','data_definition',
        'integration','troubleshooting','preference','other')),
    titulo text NOT NULL CHECK (length(titulo) BETWEEN 3 AND 120),
    conteudo text NOT NULL CHECK (length(conteudo) BETWEEN 1 AND 4000),
    criado_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    arquivado_em timestamptz
);
CREATE INDEX mcp_conhecimento_empresa ON mcp_conhecimento (company_id, atualizado_em DESC)
    WHERE arquivado_em IS NULL;
ALTER TABLE mcp_conhecimento ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_conhecimento FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_conhecimento_empresa ON mcp_conhecimento
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
