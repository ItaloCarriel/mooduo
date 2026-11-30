-- mooduo_loja_roupas 0.1.0 — modelo (produto-pai), grade de cores e tamanhos e variações.
-- O modelo é cadastro compartilhável (company_id NULL = vale para o grupo). A variação é da empresa: cada uma aponta
-- para um core_produto próprio (SKU e estoque mínimo dele). O saldo continua sendo a soma de estoque_movimento.

CREATE TABLE loja_modelo (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome             text NOT NULL,
  referencia       text NOT NULL,                               -- prefixo do SKU das variações
  categoria_id     uuid REFERENCES catalogo_categoria(id),
  ncm_id           uuid REFERENCES fiscal_ncm(id),
  preco_base       numeric(14,2) NOT NULL DEFAULT 0,
  estoque_minimo   numeric(14,3) NOT NULL DEFAULT 0,             -- sugerido nas variações novas
  observacao       text,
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
CREATE INDEX loja_modelo_company ON loja_modelo (company_id);
CREATE UNIQUE INDEX loja_modelo_referencia ON loja_modelo (company_id, upper(referencia)) NULLS NOT DISTINCT
  WHERE deleted_at IS NULL;
ALTER TABLE loja_modelo ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_modelo FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_modelo_visibilidade ON loja_modelo
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'loja.modelo'
                    AND c.record_id = loja_modelo.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

-- Grade: tamanhos e cores permitidos no modelo (linhas do modelo, viajam no evento dele).
CREATE TABLE loja_grade (
  id        uuid PRIMARY KEY,
  modelo_id uuid NOT NULL REFERENCES loja_modelo(id) ON DELETE CASCADE,
  tipo      text NOT NULL CHECK (tipo IN ('tamanho', 'cor')),
  valor     text NOT NULL,
  sequencia integer NOT NULL DEFAULT 10
);
CREATE UNIQUE INDEX loja_grade_valor ON loja_grade (modelo_id, tipo, upper(valor));
ALTER TABLE loja_grade ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_grade FORCE ROW LEVEL SECURITY;
-- a linha segue o modelo: só aparece/grava se o modelo for visível para a empresa
CREATE POLICY loja_grade_modelo ON loja_grade
  USING (EXISTS (SELECT 1 FROM loja_modelo m WHERE m.id = loja_grade.modelo_id))
  WITH CHECK (EXISTS (SELECT 1 FROM loja_modelo m WHERE m.id = loja_grade.modelo_id));

-- Variação: modelo + cor + tamanho, na empresa. O estoque é o do produto (estoque_movimento), nunca uma tabela à parte.
CREATE TABLE loja_variacao (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  modelo_id        uuid NOT NULL REFERENCES loja_modelo(id),
  produto_id       uuid NOT NULL REFERENCES core_produto(id),
  cor              text NOT NULL,
  tamanho          text NOT NULL,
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
CREATE INDEX loja_variacao_modelo ON loja_variacao (company_id, modelo_id);
CREATE UNIQUE INDEX loja_variacao_combinacao ON loja_variacao (company_id, modelo_id, upper(cor), upper(tamanho))
  WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX loja_variacao_produto ON loja_variacao (produto_id) WHERE deleted_at IS NULL;
ALTER TABLE loja_variacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_variacao FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_variacao_company ON loja_variacao
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
