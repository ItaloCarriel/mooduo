-- The old application ignores new operations and the new proposal table.
ALTER TABLE mcp_conexao DROP CONSTRAINT IF EXISTS mcp_conexao_operacoes_validas;
ALTER TABLE mcp_conexao ADD CONSTRAINT mcp_conexao_operacoes_validas CHECK (
    cardinality(operacoes) BETWEEN 1 AND 6
    AND operacoes <@ ARRAY['search','read','create','write','importar_csv','propor_publicacao']::text[]
    AND array_position(operacoes,NULL) IS NULL
);

CREATE TABLE IF NOT EXISTS mcp_lote_proposta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    tipo text NOT NULL CHECK (tipo IN ('importar_csv','propor_publicacao')),
    assinatura text NOT NULL CHECK (char_length(assinatura)=64),
    dados jsonb NOT NULL,
    estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','aprovada','rejeitada')),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '30 minutes'),
    decidida_em timestamptz,
    decidida_por uuid REFERENCES core_user(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS mcp_lote_proposta_pendente ON mcp_lote_proposta (company_id,conexao_id,estado,expira_em);
ALTER TABLE mcp_lote_proposta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_lote_proposta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_lote_proposta_empresa ON mcp_lote_proposta
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));