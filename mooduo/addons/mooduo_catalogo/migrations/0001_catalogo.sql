-- mooduo_catalogo 0.1.0 — Cadastro de Produto (docs/specs/Cadastro_Produto.md)
-- Gerado a partir dos modelos (campos.py/models.py). Tabelas de apoio, grades do produto,
-- campos novos do core_produto e migração do NCM em texto para a busca na tabela NCM.

-- A migração enxerga todas as empresas (RLS) para converter os produtos existentes.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);


CREATE TABLE fiscal_ncm (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  codigo text NOT NULL CONSTRAINT fiscal_ncm_codigo_check CHECK (codigo ~ '^[0-9]{8}$'),
  descricao text NOT NULL,
  ibpt_aliquota_nacional numeric(9,4),
  ibpt_aliquota_importada numeric(9,4),
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, codigo)
);
CREATE INDEX fiscal_ncm_company ON fiscal_ncm (company_id);
ALTER TABLE fiscal_ncm ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_ncm FORCE ROW LEVEL SECURITY;
CREATE POLICY fiscal_ncm_visibilidade ON fiscal_ncm
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'fiscal.ncm'
                    AND c.record_id = fiscal_ncm.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE fiscal_cest (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  codigo text NOT NULL CONSTRAINT fiscal_cest_codigo_check CHECK (codigo ~ '^[0-9]{7}$'),
  descricao text NOT NULL,
  segmento text,
  ncm_id uuid REFERENCES fiscal_ncm(id),
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz,
  UNIQUE NULLS NOT DISTINCT (company_id, codigo)
);
CREATE INDEX fiscal_cest_company ON fiscal_cest (company_id);
ALTER TABLE fiscal_cest ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_cest FORCE ROW LEVEL SECURITY;
CREATE POLICY fiscal_cest_visibilidade ON fiscal_cest
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'fiscal.cest'
                    AND c.record_id = fiscal_cest.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE fiscal_grupo_tributacao (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  padrao boolean NOT NULL DEFAULT false,
  ibs_cbs_cst text,
  ibs_cbs_classe_tributaria text CONSTRAINT fiscal_grupo_tributacao_ibs_cbs_classe_tributaria_check CHECK (ibs_cbs_classe_tributaria IS NULL OR ibs_cbs_classe_tributaria ~ '^[0-9]{6}$'),
  cbs_percentual numeric(9,4),
  cbs_reducao_percentual numeric(9,4),
  ibs_uf_reducao_percentual numeric(9,4),
  ibs_municipio_reducao_percentual numeric(9,4),
  observacao text,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX fiscal_grupo_tributacao_company ON fiscal_grupo_tributacao (company_id);
ALTER TABLE fiscal_grupo_tributacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_grupo_tributacao FORCE ROW LEVEL SECURITY;
CREATE POLICY fiscal_grupo_tributacao_visibilidade ON fiscal_grupo_tributacao
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'fiscal.grupo_tributacao'
                    AND c.record_id = fiscal_grupo_tributacao.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE catalogo_fabricante (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  cnpj text,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX catalogo_fabricante_company ON catalogo_fabricante (company_id);
ALTER TABLE catalogo_fabricante ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_fabricante FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_fabricante_visibilidade ON catalogo_fabricante
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.fabricante'
                    AND c.record_id = catalogo_fabricante.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE catalogo_marca (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  fabricante_id uuid REFERENCES catalogo_fabricante(id),
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX catalogo_marca_company ON catalogo_marca (company_id);
ALTER TABLE catalogo_marca ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_marca FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_marca_visibilidade ON catalogo_marca
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.marca'
                    AND c.record_id = catalogo_marca.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE catalogo_linha (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX catalogo_linha_company ON catalogo_linha (company_id);
ALTER TABLE catalogo_linha ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_linha FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_linha_visibilidade ON catalogo_linha
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.linha'
                    AND c.record_id = catalogo_linha.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE catalogo_sublinha (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome text NOT NULL,
  linha_id uuid REFERENCES catalogo_linha(id) NOT NULL,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE INDEX catalogo_sublinha_company ON catalogo_sublinha (company_id);
ALTER TABLE catalogo_sublinha ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_sublinha FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_sublinha_visibilidade ON catalogo_sublinha
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.sublinha'
                    AND c.record_id = catalogo_sublinha.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

-- ------------------------------------------------------------------ core_produto
CREATE SEQUENCE IF NOT EXISTS core_produto_codigo_interno_seq;
ALTER TABLE core_produto
  ADD COLUMN codigo_interno bigint NOT NULL DEFAULT nextval('core_produto_codigo_interno_seq') CONSTRAINT core_produto_codigo_interno_key UNIQUE,
  ADD COLUMN codigo_empresa text,
  ADD COLUMN codigo_original text,
  ADD COLUMN codigo_fornecedor text,
  ADD COLUMN referencia_fornecedor text,
  ADD COLUMN ncm_id uuid REFERENCES fiscal_ncm(id),
  ADD COLUMN cest_id uuid REFERENCES fiscal_cest(id),
  ADD COLUMN grupo_tributacao_id uuid REFERENCES fiscal_grupo_tributacao(id),
  ADD COLUMN grade text,
  ADD COLUMN embalagem text,
  ADD COLUMN quantidade_embalagem numeric(14,3),
  ADD COLUMN peso_liquido numeric(14,3),
  ADD COLUMN peso_bruto numeric(14,3),
  ADD COLUMN fabricante_id uuid REFERENCES catalogo_fabricante(id),
  ADD COLUMN marca_id uuid REFERENCES catalogo_marca(id),
  ADD COLUMN linha_id uuid REFERENCES catalogo_linha(id),
  ADD COLUMN sublinha_id uuid REFERENCES catalogo_sublinha(id),
  ADD COLUMN cor text,
  ADD COLUMN localizacao text,
  ADD COLUMN tipo_produto text DEFAULT '00',
  ADD COLUMN classe_desconto text,
  ADD COLUMN classe_comissao text,
  ADD COLUMN categoria text,
  ADD COLUMN observacao text,
  ADD COLUMN valor_compra numeric(14,2),
  ADD COLUMN custo_medio_compra numeric(14,2),
  ADD COLUMN valor_compra_anterior numeric(14,2),
  ADD COLUMN ipi_compra_percentual numeric(9,4),
  ADD COLUMN custo_fixo_percentual numeric(9,4),
  ADD COLUMN custo_variavel_percentual numeric(9,4),
  ADD COLUMN frete_percentual numeric(9,4),
  ADD COLUMN comissao_varejo_percentual numeric(9,4),
  ADD COLUMN comissao_atacado_percentual numeric(9,4),
  ADD COLUMN comissao_geral_percentual numeric(9,4),
  ADD COLUMN icms_compra_percentual numeric(9,4),
  ADD COLUMN icms_venda_percentual numeric(9,4),
  ADD COLUMN fecoep_percentual numeric(9,4),
  ADD COLUMN icms_st_compra_valor numeric(14,4),
  ADD COLUMN custo_varejo numeric(14,2),
  ADD COLUMN custo_atacado numeric(14,2),
  ADD COLUMN preco_atacado numeric(14,2),
  ADD COLUMN preco_prazo numeric(14,2),
  ADD COLUMN preco_caixa numeric(14,2),
  ADD COLUMN preco_revendedor numeric(14,2),
  ADD COLUMN margem_varejo numeric(9,4),
  ADD COLUMN margem_atacado numeric(9,4),
  ADD COLUMN margem_revenda numeric(9,4),
  ADD COLUMN percentual_atacado numeric(9,4),
  ADD COLUMN quantidade_minima_atacado numeric(14,3),
  ADD COLUMN desconto_avista_percentual numeric(9,4),
  ADD COLUMN preco_varejo_extra_1 numeric(14,2),
  ADD COLUMN preco_varejo_extra_2 numeric(14,2),
  ADD COLUMN preco_atacado_extra_1 numeric(14,2),
  ADD COLUMN preco_atacado_extra_2 numeric(14,2),
  ADD COLUMN em_promocao boolean NOT NULL DEFAULT false,
  ADD COLUMN preco_promocao numeric(14,2),
  ADD COLUMN percentual_promocao numeric(9,4),
  ADD COLUMN promocao_inicio date,
  ADD COLUMN promocao_fim date,
  ADD COLUMN origem_mercadoria text DEFAULT '0',
  ADD COLUMN icms_cst_csosn text,
  ADD COLUMN classificacao_fiscal text,
  ADD COLUMN icms_aliquota numeric(9,4),
  ADD COLUMN icms_aliquota_credito numeric(9,4),
  ADD COLUMN icms_fecoep_percentual numeric(9,4),
  ADD COLUMN codigo_selo text,
  ADD COLUMN ipi_enquadramento text,
  ADD COLUMN icms_modalidade_bc text,
  ADD COLUMN icms_st_modalidade_bc text,
  ADD COLUMN icms_st_mva_percentual numeric(9,4),
  ADD COLUMN icms_st_aliquota numeric(9,4),
  ADD COLUMN combustivel_ad_rem_icms_retido numeric(14,4),
  ADD COLUMN biodiesel_percentual numeric(9,4),
  ADD COLUMN desoneracao_motivo text,
  ADD COLUMN desoneracao_aliquota numeric(9,4),
  ADD COLUMN deduz_icms_desonerado boolean NOT NULL DEFAULT false,
  ADD COLUMN ibpt_aliquota_nacional numeric(9,4),
  ADD COLUMN ibpt_aliquota_importada numeric(9,4),
  ADD COLUMN ibs_cbs_cst text,
  ADD COLUMN ibs_cbs_classe_tributaria text,
  ADD COLUMN cbs_percentual numeric(9,4),
  ADD COLUMN cbs_reducao_percentual numeric(9,4),
  ADD COLUMN ibs_uf_reducao_percentual numeric(9,4),
  ADD COLUMN ibs_municipio_reducao_percentual numeric(9,4),
  ADD COLUMN imposto_seletivo_cst text CONSTRAINT core_produto_imposto_seletivo_cst_check CHECK (imposto_seletivo_cst IS NULL OR imposto_seletivo_cst ~ '^[0-9]{3}$'),
  ADD COLUMN imposto_seletivo_classe_tributaria text CONSTRAINT core_produto_imposto_seletivo_classe_tributaria_check CHECK (imposto_seletivo_classe_tributaria IS NULL OR imposto_seletivo_classe_tributaria ~ '^[0-9]{6}$'),
  ADD COLUMN usar_tributacao_padrao boolean NOT NULL DEFAULT false,
  ADD COLUMN pis_cst_saida text,
  ADD COLUMN cofins_cst_saida text,
  ADD COLUMN pis_percentual_saida numeric(9,4),
  ADD COLUMN cofins_percentual_saida numeric(9,4),
  ADD COLUMN ipi_cst_saida text,
  ADD COLUMN ipi_tipo_aliquota_saida text,
  ADD COLUMN cfop_saida text CONSTRAINT core_produto_cfop_saida_check CHECK (cfop_saida IS NULL OR cfop_saida ~ '^[0-9]{4}$'),
  ADD COLUMN natureza_receita text CONSTRAINT core_produto_natureza_receita_check CHECK (natureza_receita IS NULL OR natureza_receita ~ '^[0-9]{3}$'),
  ADD COLUMN pis_cst_entrada text,
  ADD COLUMN cofins_cst_entrada text,
  ADD COLUMN pis_percentual_entrada numeric(9,4),
  ADD COLUMN cofins_percentual_entrada numeric(9,4),
  ADD COLUMN ipi_cst_entrada text,
  ADD COLUMN ipi_tipo_aliquota_entrada text,
  ADD COLUMN ipi_percentual_entrada numeric(9,4),
  ADD COLUMN cfop_entrada text CONSTRAINT core_produto_cfop_entrada_check CHECK (cfop_entrada IS NULL OR cfop_entrada ~ '^[0-9]{4}$'),
  ADD COLUMN estoque_maximo numeric(14,3),
  ADD COLUMN estoque_minimo numeric(14,3),
  ADD COLUMN dias_venda bigint,
  ADD COLUMN dias_reposicao bigint,
  ADD COLUMN dias_periodo bigint,
  ADD COLUMN saidas_periodo numeric(14,3),
  ADD COLUMN dias_validade_balanca bigint,
  ADD COLUMN ultima_compra_data date,
  ADD COLUMN ultima_compra_quantidade numeric(14,3),
  ADD COLUMN desconto_maximo_percentual numeric(9,4),
  ADD COLUMN registro_anvisa text,
  ADD COLUMN anp_descricao text,
  ADD COLUMN glp_percentual numeric(9,4),
  ADD COLUMN gas_natural_nacional_percentual numeric(9,4),
  ADD COLUMN gas_natural_importado_percentual numeric(9,4),
  ADD COLUMN glp_valor_kg numeric(14,4),
  ADD COLUMN inativo boolean NOT NULL DEFAULT false,
  ADD COLUMN inativo_desde timestamptz,
  ADD COLUMN controla_validade boolean NOT NULL DEFAULT false,
  ADD COLUMN controla_serie boolean NOT NULL DEFAULT false,
  ADD COLUMN permite_alterar_descricao boolean NOT NULL DEFAULT false,
  ADD COLUMN mao_de_obra boolean NOT NULL DEFAULT false,
  ADD COLUMN controlado boolean NOT NULL DEFAULT false,
  ADD COLUMN combustivel boolean NOT NULL DEFAULT false,
  ADD COLUMN antibiotico boolean NOT NULL DEFAULT false,
  ADD COLUMN farmacia_popular boolean NOT NULL DEFAULT false,
  ADD COLUMN de_terceiros boolean NOT NULL DEFAULT false,
  ADD COLUMN balanca boolean NOT NULL DEFAULT false,
  ADD COLUMN balanca_checkout boolean NOT NULL DEFAULT false,
  ADD COLUMN balanca_por_peso boolean NOT NULL DEFAULT false,
  ADD COLUMN fracionado boolean NOT NULL DEFAULT false,
  ADD COLUMN diversos boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_gera_comissao boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_gera_comissao_promocao boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_gera_comissao_farmacia_popular boolean NOT NULL DEFAULT false,
  ADD COLUMN usa_comissao_variavel boolean NOT NULL DEFAULT false,
  ADD COLUMN usa_comissao_produto boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_valida_estoque boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_valida_gtin boolean NOT NULL DEFAULT false,
  ADD COLUMN nao_permite_desconto boolean NOT NULL DEFAULT false,
  ADD COLUMN ippt text,
  ADD COLUMN iat text,
  ADD COLUMN codigo_guia_farmacia text,
  ADD COLUMN agrotoxico boolean NOT NULL DEFAULT false,
  ADD COLUMN situacao_abc text,
  ADD COLUMN quantidade_producao numeric(14,3),
  ADD COLUMN nao_desconta_ordem_servico boolean NOT NULL DEFAULT false,
  ADD COLUMN codigo_barras_abatimento text,
  ADD COLUMN empresa_cadastro_id uuid REFERENCES core_company(id),
  ADD COLUMN preco_alterado_em timestamptz,
  ADD COLUMN estoque_atual numeric(14,3),
  ADD COLUMN estoque_importado_em timestamptz;
ALTER SEQUENCE core_produto_codigo_interno_seq OWNED BY core_produto.codigo_interno;
CREATE INDEX core_produto_ncm_id ON core_produto (ncm_id);
CREATE INDEX core_produto_grupo_tributacao_id ON core_produto (grupo_tributacao_id);
CREATE INDEX core_produto_marca_id ON core_produto (marca_id);
CREATE INDEX core_produto_gtin ON core_produto (gtin);

CREATE TABLE catalogo_produto_reducao_uf (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  uf text NOT NULL,
  reducao_icms_percentual numeric(9,4),
  reducao_st_percentual numeric(9,4),
  aplica_consumidor boolean NOT NULL DEFAULT false,
  aplica_contribuinte boolean NOT NULL DEFAULT false,
  aplica_produtor_rural boolean NOT NULL DEFAULT false
);
CREATE INDEX catalogo_produto_reducao_uf_produto ON catalogo_produto_reducao_uf (produto_id);
ALTER TABLE catalogo_produto_reducao_uf ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_reducao_uf FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_reducao_uf_produto ON catalogo_produto_reducao_uf
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_reducao_uf.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_reducao_uf.produto_id));

CREATE TABLE catalogo_produto_origem_combustivel (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  indicador_importacao text NOT NULL,
  uf text NOT NULL,
  percentual_originario_uf numeric(9,4) NOT NULL
);
CREATE INDEX catalogo_produto_origem_combustivel_produto ON catalogo_produto_origem_combustivel (produto_id);
ALTER TABLE catalogo_produto_origem_combustivel ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_origem_combustivel FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_origem_combustivel_produto ON catalogo_produto_origem_combustivel
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_origem_combustivel.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_origem_combustivel.produto_id));

CREATE TABLE catalogo_produto_especie_pagamento (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  especie text NOT NULL
);
CREATE INDEX catalogo_produto_especie_pagamento_produto ON catalogo_produto_especie_pagamento (produto_id);
ALTER TABLE catalogo_produto_especie_pagamento ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_especie_pagamento FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_especie_pagamento_produto ON catalogo_produto_especie_pagamento
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_especie_pagamento.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_especie_pagamento.produto_id));

CREATE TABLE catalogo_produto_semelhante (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  codigo_barras text NOT NULL,
  descricao text,
  quantidade numeric(14,3) DEFAULT 1,
  valor_unitario numeric(14,2),
  principal boolean NOT NULL DEFAULT false
);
CREATE INDEX catalogo_produto_semelhante_produto ON catalogo_produto_semelhante (produto_id);
ALTER TABLE catalogo_produto_semelhante ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_semelhante FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_semelhante_produto ON catalogo_produto_semelhante
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_semelhante.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_semelhante.produto_id));

CREATE TABLE catalogo_produto_preco_filial (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  filial_id uuid REFERENCES core_company(id) NOT NULL,
  varejo_percentual numeric(9,4),
  varejo_valor numeric(14,2),
  atacado_percentual numeric(9,4),
  atacado_valor numeric(14,2)
);
CREATE INDEX catalogo_produto_preco_filial_produto ON catalogo_produto_preco_filial (produto_id);
ALTER TABLE catalogo_produto_preco_filial ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_preco_filial FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_preco_filial_produto ON catalogo_produto_preco_filial
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_preco_filial.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_preco_filial.produto_id));

CREATE TABLE catalogo_produto_referencia_fornecedor (
  id uuid PRIMARY KEY,
  produto_id uuid REFERENCES core_produto(id) ON DELETE CASCADE NOT NULL,
  fornecedor_id uuid REFERENCES core_parceiro(id) NOT NULL,
  referencia text NOT NULL,
  descricao text,
  unidade_compra text,
  fator_conversao numeric(14,4) DEFAULT 1
);
CREATE INDEX catalogo_produto_referencia_fornecedor_produto ON catalogo_produto_referencia_fornecedor (produto_id);
ALTER TABLE catalogo_produto_referencia_fornecedor ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_produto_referencia_fornecedor FORCE ROW LEVEL SECURITY;
-- a linha segue o produto: só aparece/grava se o produto for visível para a empresa
CREATE POLICY catalogo_produto_referencia_fornecedor_produto ON catalogo_produto_referencia_fornecedor
  USING (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_referencia_fornecedor.produto_id))
  WITH CHECK (EXISTS (SELECT 1 FROM core_produto p WHERE p.id = catalogo_produto_referencia_fornecedor.produto_id));

-- ------------------------------------------------------------------ dados de referência
-- Alguns NCM e CEST reais para começar (todas as empresas). A tabela completa pode ser
-- importada depois; o produto só escolhe códigos que estão cadastrados aqui.
INSERT INTO fiscal_ncm (id, codigo, descricao, hlc, sync_status) VALUES
  (gen_random_uuid(), '09012100', 'Café torrado, não descafeinado', 'migracao', 'synced'),
  (gen_random_uuid(), '22011000', 'Águas minerais e águas gaseificadas', 'migracao', 'synced'),
  (gen_random_uuid(), '22021000', 'Águas com açúcar ou aromatizadas (refrigerantes)', 'migracao', 'synced'),
  (gen_random_uuid(), '22030000', 'Cervejas de malte', 'migracao', 'synced'),
  (gen_random_uuid(), '20098990', 'Sucos de outras frutas', 'migracao', 'synced'),
  (gen_random_uuid(), '19059090', 'Pães, bolos e produtos de padaria — outros', 'migracao', 'synced'),
  (gen_random_uuid(), '19042000', 'Preparações de flocos de cereais (granola)', 'migracao', 'synced'),
  (gen_random_uuid(), '04061010', 'Queijos frescos — mussarela', 'migracao', 'synced'),
  (gen_random_uuid(), '04069090', 'Outros queijos', 'migracao', 'synced'),
  (gen_random_uuid(), '04090000', 'Mel natural', 'migracao', 'synced'),
  (gen_random_uuid(), '15092000', 'Azeite de oliva extravirgem', 'migracao', 'synced'),
  (gen_random_uuid(), '21069090', 'Outras preparações alimentícias', 'migracao', 'synced'),
  (gen_random_uuid(), '03028990', 'Outros peixes frescos ou refrigerados', 'migracao', 'synced'),
  (gen_random_uuid(), '84213100', 'Filtros de entrada de ar para motores', 'migracao', 'synced'),
  (gen_random_uuid(), '27101259', 'Outras gasolinas (gasolina C)', 'migracao', 'synced'),
  (gen_random_uuid(), '30049099', 'Outros medicamentos em doses', 'migracao', 'synced'),
  (gen_random_uuid(), '33051000', 'Xampus', 'migracao', 'synced');

INSERT INTO fiscal_cest (id, codigo, descricao, segmento, ncm_id, hlc, sync_status) VALUES
  (gen_random_uuid(), '0302100', 'Cerveja em garrafa de vidro retornável', 'Bebidas alcoólicas',
   (SELECT id FROM fiscal_ncm WHERE codigo = '22030000'), 'migracao', 'synced'),
  (gen_random_uuid(), '0301000', 'Refrigerante em garrafa com capacidade igual ou superior a 600 ml',
   'Bebidas não alcoólicas', (SELECT id FROM fiscal_ncm WHERE codigo = '22021000'), 'migracao', 'synced'),
  (gen_random_uuid(), '1300100', 'Medicamentos de referência — positiva', 'Medicamentos',
   (SELECT id FROM fiscal_ncm WHERE codigo = '30049099'), 'migracao', 'synced'),
  (gen_random_uuid(), '0600200', 'Gasolina automotiva comum', 'Combustíveis',
   (SELECT id FROM fiscal_ncm WHERE codigo = '27101259'), 'migracao', 'synced');

-- ------------------------------------------------------------------ migração dos produtos existentes
-- NCM em texto → registro na tabela NCM (códigos que ainda não existem entram como "a revisar").
INSERT INTO fiscal_ncm (id, codigo, descricao, hlc)
SELECT gen_random_uuid(), p.ncm, 'NCM vindo do cadastro anterior (revise a descrição)', 'migracao'
  FROM (SELECT DISTINCT ncm FROM core_produto WHERE ncm IS NOT NULL) p
 WHERE NOT EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.codigo = p.ncm AND n.company_id IS NULL);

UPDATE core_produto p
   SET ncm_id = (SELECT n.id FROM fiscal_ncm n WHERE n.codigo = p.ncm AND n.company_id IS NULL),
       inativo = NOT p.ativo,
       inativo_desde = CASE WHEN p.ativo THEN NULL ELSE p.local_updated_at END,
       empresa_cadastro_id = p.company_id,
       preco_alterado_em = p.local_updated_at;

ALTER TABLE core_produto DROP COLUMN ncm;

