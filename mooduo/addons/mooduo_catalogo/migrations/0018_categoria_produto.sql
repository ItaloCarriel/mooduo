-- Categoria de produto (com foto): o cardápio do restaurante e as vendas passam a se organizar por ela.
CREATE TABLE catalogo_categoria (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),            -- NULL = vale para todas as empresas
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  nome             text NOT NULL,
  sequencia        integer NOT NULL DEFAULT 10,
  imagem           bytea,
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
CREATE INDEX catalogo_categoria_company ON catalogo_categoria (company_id);
ALTER TABLE catalogo_categoria ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_categoria FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_categoria_visibilidade ON catalogo_categoria
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.categoria'
                    AND c.record_id = catalogo_categoria.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE core_produto ADD COLUMN categoria_id uuid REFERENCES catalogo_categoria(id) ON DELETE SET NULL;
CREATE INDEX core_produto_categoria ON core_produto (categoria_id) WHERE categoria_id IS NOT NULL;
