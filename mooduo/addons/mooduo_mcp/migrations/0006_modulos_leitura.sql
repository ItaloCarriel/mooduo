ALTER TABLE mcp_conexao ADD COLUMN modulos_leitura text[] NOT NULL DEFAULT '{}';
ALTER TABLE mcp_oauth_codigo ADD COLUMN modulos_leitura text[] NOT NULL DEFAULT '{}';
