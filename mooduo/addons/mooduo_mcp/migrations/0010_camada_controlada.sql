-- P0 do MCP (plano do Arquiteto rev 1.1): camada genérica controlada, auditoria, propostas de ação e idempotência.
-- Sem mcp_log, sem mcp_escopo e sem coluna nova em svc_token: tudo estende mcp_conexao e mcp_requisicao.

-- Perfil da conexão: 'legado' mantém as conexões já emitidas exatamente como eram (sem camada genérica).
ALTER TABLE mcp_conexao ADD COLUMN perfil text NOT NULL DEFAULT 'legado'
    CHECK (perfil IN ('legado','leitura','operacional','amplo'));
ALTER TABLE mcp_conexao ADD COLUMN nivel_max text NOT NULL DEFAULT 'A' CHECK (nivel_max IN ('A','B'));
ALTER TABLE mcp_conexao ADD COLUMN emitida_por uuid REFERENCES core_user(id) ON DELETE SET NULL;
ALTER TABLE mcp_conexao ADD COLUMN substitui_id uuid REFERENCES mcp_conexao(id) ON DELETE SET NULL;
ALTER TABLE mcp_conexao ADD COLUMN cliente_nome text CHECK (cliente_nome IS NULL OR length(cliente_nome) <= 80);
-- A escrita deixa de ser só do mooduo_core: o limite real é o contrato no manifesto (contratos.py) + denylist.
ALTER TABLE mcp_conexao DROP CONSTRAINT mcp_conexao_escrita_limite;
ALTER TABLE mcp_conexao ADD CONSTRAINT mcp_conexao_escrita_limite CHECK (
    modulos_escrita <@ modulos_leitura
    AND cardinality(modulos_escrita) <= 40
    AND array_position(modulos_escrita, NULL) IS NULL
    AND (perfil IN ('operacional','amplo') OR modulos_escrita <@ ARRAY['mooduo_core']::text[])
);

-- Auditoria: a mesma tabela, com o que foi feito e sem nenhum valor de campo (só nomes e o hash dos argumentos).
ALTER TABLE mcp_requisicao ADD COLUMN ferramenta text CHECK (ferramenta IS NULL OR length(ferramenta) <= 120);
ALTER TABLE mcp_requisicao ADD COLUMN modelo text CHECK (modelo IS NULL OR length(modelo) <= 80);
ALTER TABLE mcp_requisicao ADD COLUMN operacao text CHECK (operacao IS NULL OR length(operacao) <= 40);
ALTER TABLE mcp_requisicao ADD COLUMN nivel text CHECK (nivel IS NULL OR nivel IN ('L','A','B','C'));
ALTER TABLE mcp_requisicao ADD COLUMN escrita boolean NOT NULL DEFAULT false;
ALTER TABLE mcp_requisicao ADD COLUMN simulado boolean NOT NULL DEFAULT false;
ALTER TABLE mcp_requisicao ADD COLUMN registro_ids uuid[] CHECK (registro_ids IS NULL OR cardinality(registro_ids) <= 100);
ALTER TABLE mcp_requisicao ADD COLUMN campos text[] CHECK (campos IS NULL OR cardinality(campos) <= 200);
ALTER TABLE mcp_requisicao ADD COLUMN codigo_erro text CHECK (codigo_erro IS NULL OR length(codigo_erro) <= 40);
ALTER TABLE mcp_requisicao ADD COLUMN duracao_ms integer;
ALTER TABLE mcp_requisicao ADD COLUMN bytes_resposta integer;
ALTER TABLE mcp_requisicao ADD COLUMN hash_args text CHECK (hash_args IS NULL OR hash_args ~ '^[a-f0-9]{64}$');
ALTER TABLE mcp_requisicao ADD COLUMN cliente text CHECK (cliente IS NULL OR length(cliente) <= 80);
ALTER TABLE mcp_requisicao ADD COLUMN ip_prefixo text CHECK (ip_prefixo IS NULL OR length(ip_prefixo) <= 64);
ALTER TABLE mcp_requisicao ADD COLUMN proposta_id uuid;
ALTER TABLE mcp_requisicao DROP CONSTRAINT IF EXISTS mcp_requisicao_resultado_check;
ALTER TABLE mcp_requisicao ADD CONSTRAINT mcp_requisicao_resultado_check
    CHECK (resultado IN ('ok','erro','notificacao','recusa','proposta','limite'));
-- Cotas de escrita (30/min, 500/dia) e teto de propostas contam aqui (Integrações I5).
CREATE INDEX mcp_requisicao_conexao_tempo ON mcp_requisicao (conexao_id, criado_em);

-- Trilha imutável: requisição registrada não se altera (a retenção de 30 dias continua apagando as antigas).
CREATE FUNCTION mcp_requisicao_sem_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'mcp_requisicao é só inserção';
END $$;
CREATE TRIGGER mcp_requisicao_sem_update BEFORE UPDATE ON mcp_requisicao
    FOR EACH ROW EXECUTE FUNCTION mcp_requisicao_sem_update();

-- Proposta de ação (nível B): a IA prepara, um humano diferente do responsável aprova na tela (D20).
CREATE TABLE mcp_acao_proposta (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    acao text NOT NULL CHECK (length(acao) BETWEEN 3 AND 80),
    modelo text NOT NULL,
    registro_id uuid,                 -- NULL na criação em lote genérica (mais de 10 registros)
    versao integer,
    argumentos jsonb NOT NULL,
    previa jsonb NOT NULL,
    estado text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente','aprovada','rejeitada','expirada','falhou')),
    criada_em timestamptz NOT NULL DEFAULT now(),
    expira_em timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    decidida_em timestamptz,
    decidida_por uuid REFERENCES core_user(id) ON DELETE SET NULL,
    resultado jsonb
);
CREATE INDEX mcp_acao_proposta_empresa ON mcp_acao_proposta (company_id, estado, criada_em DESC);
CREATE INDEX mcp_acao_proposta_conexao ON mcp_acao_proposta (conexao_id, criada_em);
ALTER TABLE mcp_acao_proposta ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_acao_proposta FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_acao_proposta_empresa ON mcp_acao_proposta
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

-- Idempotência: o mesmo desenho do svc_idempotencia (api_servicos.py:98-118), por conexão MCP.
-- A chave repetida com argumentos diferentes é recusada (hash_args).
CREATE TABLE mcp_idempotencia (
    company_id uuid NOT NULL REFERENCES core_company(id) ON DELETE CASCADE,
    conexao_id uuid NOT NULL REFERENCES mcp_conexao(id) ON DELETE CASCADE,
    chave text NOT NULL CHECK (length(chave) BETWEEN 8 AND 120),
    ferramenta text NOT NULL,
    hash_args text NOT NULL,
    resposta jsonb NOT NULL,
    criada_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conexao_id, chave)
);
CREATE INDEX mcp_idempotencia_retencao ON mcp_idempotencia (company_id, criada_em);
ALTER TABLE mcp_idempotencia ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_idempotencia FORCE ROW LEVEL SECURITY;
CREATE POLICY mcp_idempotencia_empresa ON mcp_idempotencia
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
