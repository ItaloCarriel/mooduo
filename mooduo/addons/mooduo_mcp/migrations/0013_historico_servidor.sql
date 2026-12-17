-- Histórico do Servidor MCP: cada "Gerar ferramenta" vira um evento (quem, quando, módulo e modo).
-- mcp_modulo_ferramentas guarda só o estado atual de cada módulo; o histórico lateral da tela vem desta tabela.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE mcp_servidor_evento (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    modulo text NOT NULL CHECK (length(modulo) BETWEEN 2 AND 64),
    acao text NOT NULL CHECK (acao IN ('gerou','alterou','regerou')),
    modo_anterior text CHECK (modo_anterior IN ('leitura','todas')),
    modo text NOT NULL CHECK (modo IN ('leitura','todas')),
    usuario_id uuid REFERENCES core_user(id) ON DELETE SET NULL,
    criado_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mcp_servidor_evento_empresa ON mcp_servidor_evento (company_id, criado_em DESC);
ALTER TABLE mcp_servidor_evento ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_servidor_evento FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_servidor_evento_empresa ON mcp_servidor_evento
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

-- O que já estava gerado entra como o primeiro evento de cada módulo, com o autor e a hora da última alteração.
INSERT INTO mcp_servidor_evento (id, company_id, modulo, acao, modo, usuario_id, criado_em)
SELECT gen_random_uuid(), company_id, modulo, 'gerou', modo, alterado_por, alterado_em
  FROM mcp_modulo_ferramentas;
