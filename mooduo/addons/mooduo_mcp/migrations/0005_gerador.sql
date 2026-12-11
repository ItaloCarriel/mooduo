CREATE TABLE mcp_modulo_ferramentas (
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    modulo text NOT NULL CHECK (length(modulo) BETWEEN 2 AND 64),
    modo text NOT NULL CHECK (modo IN ('leitura','todas')),
    alterado_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    alterado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, modulo)
);
ALTER TABLE mcp_modulo_ferramentas ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_modulo_ferramentas FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_modulo_ferramentas_empresa ON mcp_modulo_ferramentas
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
