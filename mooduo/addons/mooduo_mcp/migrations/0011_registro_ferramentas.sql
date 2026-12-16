-- Registro de ferramentas MCP: o administrador liga operações de contratos revisados em código,
-- escolhe os campos e quais usuários podem usá-las. Sem linha de permissão, ninguém usa.
CREATE TABLE mcp_ferramenta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    nome text NOT NULL CHECK (nome ~ '^[a-z][a-z0-9_]{2,63}$'),
    modelo text NOT NULL CHECK (length(modelo) BETWEEN 3 AND 64),
    operacao text NOT NULL CHECK (operacao IN ('search','read','create','write')),
    ativa boolean NOT NULL DEFAULT true,
    limite_max smallint NOT NULL DEFAULT 30 CHECK (limite_max BETWEEN 1 AND 100),
    alterado_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    alterado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, nome),
    UNIQUE (company_id, modelo, operacao)
);
CREATE TABLE mcp_ferramenta_campo (
    ferramenta_id uuid NOT NULL REFERENCES mcp_ferramenta(id) ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    campo text NOT NULL CHECK (campo ~ '^[a-z][a-z0-9_]{0,63}$'),
    habilitado boolean NOT NULL DEFAULT false,
    obrigatorio boolean NOT NULL DEFAULT false,
    PRIMARY KEY (ferramenta_id, campo)
);
CREATE TABLE mcp_ferramenta_permissao (
    ferramenta_id uuid NOT NULL REFERENCES mcp_ferramenta(id) ON DELETE CASCADE,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
    PRIMARY KEY (ferramenta_id, user_id)
);
ALTER TABLE mcp_ferramenta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_ferramenta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_ferramenta_empresa ON mcp_ferramenta
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
ALTER TABLE mcp_ferramenta_campo ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_ferramenta_campo FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_ferramenta_campo_empresa ON mcp_ferramenta_campo
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
ALTER TABLE mcp_ferramenta_permissao ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_ferramenta_permissao FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_ferramenta_permissao_empresa ON mcp_ferramenta_permissao
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
-- Chave manual só usa as ferramentas registradas se foi emitida com essa opção (padrão: não).
-- Conexão OAuth segue a lista de ferramentas aprovada no consentimento (ferramentas_oauth).
ALTER TABLE mcp_conexao ADD COLUMN registro boolean NOT NULL DEFAULT false;
