-- Fotos de produto pelo MCP: envio temporário (código FT-XXXXXX) e proposta aprovada no ERP.
CREATE TABLE mcp_foto_envio (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
    codigo text NOT NULL CHECK (codigo ~ '^FT-[A-Z2-9]{6}$'),
    nome text NOT NULL CHECK (char_length(nome) BETWEEN 1 AND 120),
    dados bytea NOT NULL CHECK (octet_length(dados) BETWEEN 1 AND 524288),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '30 minutes'),
    UNIQUE (company_id, codigo)
);
CREATE INDEX mcp_foto_envio_usuario ON mcp_foto_envio (company_id, user_id, expira_em);
ALTER TABLE mcp_foto_envio ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_foto_envio FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_foto_envio_empresa ON mcp_foto_envio
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

CREATE TABLE mcp_foto_proposta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    produto_id uuid NOT NULL,
    sku text NOT NULL,
    versao integer,
    tinha_foto boolean NOT NULL,
    dados bytea NOT NULL CHECK (octet_length(dados) BETWEEN 1 AND 524288),
    estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','aprovada','rejeitada')),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '30 minutes'),
    decidida_em timestamptz,
    decidida_por uuid REFERENCES core_user(id) ON DELETE SET NULL
);
CREATE INDEX mcp_foto_proposta_empresa ON mcp_foto_proposta (company_id, conexao_id, estado, expira_em);
ALTER TABLE mcp_foto_proposta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_foto_proposta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_foto_proposta_empresa ON mcp_foto_proposta
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
