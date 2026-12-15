ALTER TABLE mcp_conexao ADD COLUMN modulos_escrita text[] NOT NULL DEFAULT '{}';
ALTER TABLE mcp_conexao ADD CONSTRAINT mcp_conexao_escrita_limite CHECK (
    modulos_escrita <@ ARRAY['mooduo_core']::text[]
    AND modulos_escrita <@ modulos_leitura
    AND array_position(modulos_escrita, NULL) IS NULL
);

CREATE TABLE mcp_cadastro_proposta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    cadastro text NOT NULL CHECK (cadastro IN ('etiqueta_gerencial')),
    operacao text NOT NULL CHECK (operacao IN ('create','write')),
    registro_id uuid,
    resultado_id uuid,
    antes jsonb NOT NULL,
    nome text NOT NULL CHECK (char_length(nome) BETWEEN 1 AND 80),
    estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','aprovada','rejeitada')),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '30 minutes'),
    decidida_em timestamptz,
    decidida_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    CHECK ((operacao='write') = (registro_id IS NOT NULL))
);
CREATE INDEX mcp_cadastro_proposta_pendentes ON mcp_cadastro_proposta(company_id,conexao_id,estado,expira_em);
ALTER TABLE mcp_cadastro_proposta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_cadastro_proposta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_cadastro_proposta_empresa ON mcp_cadastro_proposta
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
