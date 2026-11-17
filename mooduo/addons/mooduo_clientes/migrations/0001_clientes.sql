-- mooduo_clientes 0.1.0 — Cadastro de Cliente (docs/specs/Cadastro_Cliente.md)
-- A migração enxerga todas as empresas para completar as fichas que já existem.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

-- ------------------------------------------------------------------ classe fiscal, grupo, classe
CREATE TABLE clientes_classe_fiscal (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, nome)
);
CREATE INDEX clientes_classe_fiscal_company ON clientes_classe_fiscal (company_id);
ALTER TABLE clientes_classe_fiscal ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_classe_fiscal FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_classe_fiscal_visibilidade ON clientes_classe_fiscal
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.classe_fiscal'
                    AND c.record_id = clientes_classe_fiscal.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE clientes_grupo (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  descricao text NOT NULL,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, descricao)
);
CREATE INDEX clientes_grupo_company ON clientes_grupo (company_id);
ALTER TABLE clientes_grupo ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_grupo FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_grupo_visibilidade ON clientes_grupo
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.grupo'
                    AND c.record_id = clientes_grupo.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE clientes_classe (
  id uuid PRIMARY KEY,
  company_id uuid REFERENCES core_company(id),
  shared boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  mensagem_operador text,
  tipo text,
  inativo boolean NOT NULL DEFAULT false,
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, nome)
);
CREATE INDEX clientes_classe_company ON clientes_classe (company_id);
ALTER TABLE clientes_classe ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_classe FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_classe_visibilidade ON clientes_classe
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'clientes.classe'
                    AND c.record_id = clientes_classe.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE clientes_classe_item (
  id uuid PRIMARY KEY,
  classe_id uuid NOT NULL REFERENCES clientes_classe(id) ON DELETE CASCADE,
  produto_id uuid NOT NULL REFERENCES core_produto(id),
  prazo_medio bigint,
  especie_pagamento text,
  acrescimo_percentual numeric(9,4),
  acrescimo_valor numeric(14,2),
  valor_maximo numeric(14,2),
  tipo_desconto text,
  valor_classe numeric(14,2),
  valor_varejo numeric(14,2),
  preco_fixo boolean NOT NULL DEFAULT false
);
CREATE INDEX clientes_classe_item_classe ON clientes_classe_item (classe_id);
ALTER TABLE clientes_classe_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_classe_item FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_classe_item_classe ON clientes_classe_item
  USING (EXISTS (SELECT 1 FROM clientes_classe c WHERE c.id = clientes_classe_item.classe_id))
  WITH CHECK (EXISTS (SELECT 1 FROM clientes_classe c WHERE c.id = clientes_classe_item.classe_id));

-- ------------------------------------------------------------------ ficha da pessoa
CREATE SEQUENCE IF NOT EXISTS core_parceiro_codigo_seq;
ALTER TABLE core_parceiro
  ADD COLUMN codigo bigint NOT NULL DEFAULT nextval('core_parceiro_codigo_seq'),
  ADD COLUMN tipo_pessoa text NOT NULL DEFAULT 'fisica',
  ADD COLUMN apelido text,
  ADD COLUMN cpf text,
  ADD COLUMN rg text,
  ADD COLUMN orgao_expedidor text,
  ADD COLUMN uf_documento text,
  ADD COLUMN data_expedicao date,
  ADD COLUMN inscricao_estadual text,
  ADD COLUMN sexo text,
  ADD COLUMN estado_civil text,
  ADD COLUMN nascimento date,
  ADD COLUMN local_nascimento text,
  ADD COLUMN uf_nascimento text,
  ADD COLUMN pai text,
  ADD COLUMN mae text,
  ADD COLUMN telefone_2 text,
  ADD COLUMN cep text,
  ADD COLUMN logradouro text,
  ADD COLUMN numero text,
  ADD COLUMN bairro text,
  ADD COLUMN cidade text,
  ADD COLUMN estado text,
  ADD COLUMN endereco_anterior text,
  ADD COLUMN cadastro_vence boolean NOT NULL DEFAULT false,
  ADD COLUMN data_vencimento_cadastro date,
  ADD COLUMN vendedor_id uuid REFERENCES core_parceiro(id),
  ADD COLUMN classe_fiscal_id uuid REFERENCES clientes_classe_fiscal(id),
  ADD COLUMN classe_cliente_id uuid REFERENCES clientes_classe(id),
  ADD COLUMN grupo_cliente_id uuid REFERENCES clientes_grupo(id),
  ADD COLUMN documento_padrao text,
  ADD COLUMN observacao text,
  ADD COLUMN eh_cliente boolean NOT NULL DEFAULT true,
  ADD COLUMN eh_funcionario boolean NOT NULL DEFAULT false,
  ADD COLUMN eh_fornecedor boolean NOT NULL DEFAULT false,
  ADD COLUMN eh_transporte boolean NOT NULL DEFAULT false,
  ADD COLUMN eh_representante boolean NOT NULL DEFAULT false,
  ADD COLUMN cobrador boolean NOT NULL DEFAULT false,
  ADD COLUMN tecnico boolean NOT NULL DEFAULT false,
  ADD COLUMN comissionado boolean NOT NULL DEFAULT false,
  ADD COLUMN trabalha_para_empresa boolean NOT NULL DEFAULT false,
  ADD COLUMN enquadramento_fiscal text,
  ADD COLUMN renda_extra numeric(14,2),
  ADD COLUMN local_trabalho text,
  ADD COLUMN endereco_trabalho text,
  ADD COLUMN cargo text,
  ADD COLUMN salario numeric(14,2),
  ADD COLUMN profissao text,
  ADD COLUMN codigo_funcionario text,
  ADD COLUMN data_admissao date,
  ADD COLUMN comissao_extra_venda numeric(9,4),
  ADD COLUMN comissao_extra_servico numeric(9,4),
  ADD COLUMN expediente text,
  ADD COLUMN entrada text,
  ADD COLUMN saida text,
  ADD COLUMN primeiro_turno text,
  ADD COLUMN segundo_turno text,
  ADD COLUMN foto bytea,
  ADD COLUMN classe_pontuacao text,
  ADD COLUMN antt text,
  ADD COLUMN placa text,
  ADD COLUMN usuario text,
  ADD COLUMN cota text,
  ADD COLUMN identificador_posto text,
  ADD COLUMN meta_comissao numeric(9,4),
  ADD COLUMN conjuge_nome text,
  ADD COLUMN conjuge_cpf text,
  ADD COLUMN conjuge_rg text,
  ADD COLUMN conjuge_salario numeric(14,2),
  ADD COLUMN quantidade_filhos bigint,
  ADD COLUMN credito_autorizado boolean NOT NULL DEFAULT false,
  ADD COLUMN limite_credito numeric(14,2),
  ADD COLUMN usa_requisicao boolean NOT NULL DEFAULT false,
  ADD COLUMN dia_pagamento bigint,
  ADD COLUMN casa_propria boolean NOT NULL DEFAULT false,
  ADD COLUMN tipo_casa text,
  ADD COLUMN valor_aluguel numeric(14,2),
  ADD COLUMN possui_veiculo boolean NOT NULL DEFAULT false,
  ADD COLUMN veiculo_marca text,
  ADD COLUMN veiculo_modelo text,
  ADD COLUMN cartao_credito text,
  ADD COLUMN cartao_bandeira text,
  ADD COLUMN cartao_codigo_barras text,
  ADD COLUMN administradora text,
  ADD COLUMN dia_vencimento bigint,
  ADD COLUMN senha_venda_prazo text,
  ADD COLUMN acrescimo_forma_pagamento_percentual numeric(9,4),
  ADD COLUMN acrescimo_prazo_pdv_percentual numeric(9,4),
  ADD COLUMN documento_padrao_pdv text,
  ADD COLUMN tipo_preco text,
  ADD COLUMN emissor_cheque boolean NOT NULL DEFAULT false,
  ADD COLUMN carencia_dias bigint,
  ADD COLUMN dias_atualizar_cadastro bigint,
  ADD COLUMN exigir_placa_venda boolean NOT NULL DEFAULT false,
  ADD COLUMN solicitar_autorizacao_venda boolean NOT NULL DEFAULT false,
  ADD COLUMN banco text,
  ADD COLUMN agencia text,
  ADD COLUMN conta text,
  ADD COLUMN digitos text,
  ADD COLUMN documento_favorecido text,
  ADD COLUMN favorecido_proprio boolean NOT NULL DEFAULT false,
  ADD COLUMN razao_social text,
  ADD COLUMN nome_fantasia text,
  ADD COLUMN cnpj text,
  ADD COLUMN inscricao_municipal text,
  ADD COLUMN suframa text,
  ADD COLUMN fax text,
  ADD COLUMN site text,
  ADD COLUMN representante_1_id uuid REFERENCES core_parceiro(id),
  ADD COLUMN representante_2_id uuid REFERENCES core_parceiro(id),
  ADD COLUMN tipo_representacao text,
  ADD COLUMN ramo_atividade text,
  ADD COLUMN regime_tributacao_especial text,
  ADD COLUMN empresa_matriz_id uuid REFERENCES core_parceiro(id),
  ADD COLUMN placa_uf text,
  ADD COLUMN percentual_comissao numeric(9,4),
  ADD COLUMN pagamento_avista boolean NOT NULL DEFAULT false,
  ADD COLUMN duplicata_aberta numeric(14,2) NOT NULL DEFAULT 0,
  ADD COLUMN duplicata_vencida numeric(14,2) NOT NULL DEFAULT 0,
  ADD COLUMN debito_cheque numeric(14,2) NOT NULL DEFAULT 0,
  ADD COLUMN cheque_sem_saldo numeric(14,2) NOT NULL DEFAULT 0,
  ADD COLUMN saldo_documento_credito numeric(14,2) NOT NULL DEFAULT 0,
  ADD CONSTRAINT core_parceiro_tipo_pessoa_check CHECK (tipo_pessoa IN ('fisica', 'juridica')),
  ADD CONSTRAINT core_parceiro_enquadramento_check CHECK (
    enquadramento_fiscal IS NULL OR enquadramento_fiscal IN ('consumidor_final', 'contribuinte_icms', 'produtor_rural')),
  ADD CONSTRAINT core_parceiro_tipo_preco_check CHECK (tipo_preco IS NULL OR tipo_preco IN ('varejo', 'atacado')),
  ADD CONSTRAINT core_parceiro_cpf_check CHECK (cpf IS NULL OR cpf ~ '^[0-9]{11}$'),
  ADD CONSTRAINT core_parceiro_cnpj_check CHECK (cnpj IS NULL OR cnpj ~ '^[0-9]{14}$');
ALTER SEQUENCE core_parceiro_codigo_seq OWNED BY core_parceiro.codigo;
CREATE UNIQUE INDEX core_parceiro_codigo_key ON core_parceiro (codigo);

-- CNPJ já gravado em cpf_cnpj vira pessoa jurídica; CPF continua pessoa física.
UPDATE core_parceiro
   SET tipo_pessoa = 'juridica', cnpj = cpf_cnpj, razao_social = nome
 WHERE cpf_cnpj ~ '^[0-9]{14}$';
UPDATE core_parceiro
   SET cpf = cpf_cnpj
 WHERE cpf_cnpj ~ '^[0-9]{11}$';

-- ------------------------------------------------------------------ grades da pessoa
CREATE TABLE clientes_referencia_comercial (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  nome text NOT NULL,
  telefone text,
  observacao text
);
CREATE TABLE clientes_pessoa_autorizada (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  nome text NOT NULL,
  grau_parentesco text,
  telefone text
);
CREATE TABLE clientes_referencia_pessoal (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  nome text NOT NULL,
  telefone text,
  observacao text
);
CREATE TABLE clientes_avalista_referencia (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  nome text NOT NULL,
  telefone text,
  observacao text
);
CREATE TABLE clientes_propriedade_rural (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  nome text NOT NULL,
  inscricao_estadual text,
  municipio text,
  uf text,
  area_hectares numeric(14,3),
  nirf text
);
CREATE TABLE clientes_prescricao (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  descricao text NOT NULL,
  medico text,
  data date,
  observacao text
);
CREATE TABLE clientes_pessoa_senha (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  descricao text NOT NULL,
  senha text
);
CREATE TABLE clientes_observacao_livre (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  texto text NOT NULL,
  data date
);
CREATE TABLE clientes_email_envio (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  destinatario text,
  assunto text NOT NULL,
  corpo text,
  enviado_em timestamptz
);
CREATE TABLE clientes_referencia_colaborador (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  colaborador_id uuid NOT NULL REFERENCES core_parceiro(id),
  descricao text
);
CREATE TABLE clientes_conta_bancaria (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  banco text NOT NULL,
  agencia text,
  conta text,
  digitos text,
  documento_favorecido text,
  favorecido_proprio boolean NOT NULL DEFAULT false
);
CREATE TABLE clientes_tanque_leite (
  id uuid PRIMARY KEY,
  pessoa_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE CASCADE,
  identificacao text NOT NULL,
  capacidade_litros numeric(14,3),
  observacao text
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'clientes_referencia_comercial', 'clientes_pessoa_autorizada', 'clientes_referencia_pessoal',
    'clientes_avalista_referencia', 'clientes_propriedade_rural', 'clientes_prescricao',
    'clientes_pessoa_senha', 'clientes_observacao_livre', 'clientes_email_envio',
    'clientes_referencia_colaborador', 'clientes_conta_bancaria', 'clientes_tanque_leite'
  ]
  LOOP
    EXECUTE format('CREATE INDEX %I ON %I (pessoa_id)', t || '_pessoa', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (EXISTS (SELECT 1 FROM core_parceiro p WHERE p.id = %I.pessoa_id)) '
      'WITH CHECK (EXISTS (SELECT 1 FROM core_parceiro p WHERE p.id = %I.pessoa_id))',
      t || '_vis', t, t, t);
  END LOOP;
END $$;

-- ------------------------------------------------------------------ cliente avulso (cupom / posto)
CREATE TABLE clientes_avulso (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome text NOT NULL,
  endereco text,
  documento text,
  email text,
  inscricao_estadual text,
  placa text,
  quilometragem bigint,
  contexto text NOT NULL DEFAULT 'cupom' CHECK (contexto IN ('cupom', 'posto')),
  origin_node_id uuid,
  version bigint NOT NULL DEFAULT 1,
  cloud_version bigint,
  hlc text NOT NULL,
  sync_status sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz,
  deleted_at timestamptz,
  CONSTRAINT clientes_avulso_documento_check CHECK (documento IS NULL OR documento ~ '^([0-9]{11}|[0-9]{14})$')
);
CREATE INDEX clientes_avulso_company ON clientes_avulso (company_id);
ALTER TABLE clientes_avulso ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes_avulso FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_avulso_visibilidade ON clientes_avulso
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
