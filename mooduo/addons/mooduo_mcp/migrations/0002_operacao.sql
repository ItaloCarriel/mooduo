ALTER TABLE mcp_conexao ADD COLUMN usos bigint NOT NULL DEFAULT 0;
ALTER TABLE mcp_conexao ADD COLUMN ultimo_uso timestamptz;
CREATE TABLE mcp_requisicao (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    metodo text NOT NULL CHECK (metodo IN ('initialize','ping','tools/list','tools/call','outro')),
    resultado text NOT NULL CHECK (resultado IN ('ok','erro','notificacao')),
    criado_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mcp_requisicao_empresa ON mcp_requisicao(company_id,id DESC);
CREATE INDEX mcp_requisicao_retencao ON mcp_requisicao(company_id,criado_em);
ALTER TABLE mcp_requisicao ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_requisicao FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_requisicao_empresa_policy ON mcp_requisicao
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
