-- Recibo idempotente de envio interno MCP; sem corpo, sem número, sem credenciais.
CREATE TABLE mcp_chat_envio (
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
    nonce uuid NOT NULL,
    canal_id uuid NOT NULL,
    corpo_sha256 text NOT NULL CHECK (corpo_sha256 ~ '^[0-9a-f]{64}$'),
    mensagem_id uuid NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, user_id, nonce)
);
ALTER TABLE mcp_chat_envio ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_chat_envio FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_chat_envio_empresa ON mcp_chat_envio
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

-- Congela a versão de cada contrato de chat que o usuário efetivamente consentiu.
ALTER TABLE mcp_oauth_codigo ADD COLUMN chat_versoes jsonb;
ALTER TABLE mcp_conexao ADD COLUMN chat_versoes jsonb;
