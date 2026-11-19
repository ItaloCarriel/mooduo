-- O tipo de produto deixa de ser a lista fixa (00, 01…) e passa a ser um cadastro,
-- com as contas de despesa, receita, CMV e estoque. Sem conta de estoque provisório.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE catalogo_tipo_produto (
  id               uuid PRIMARY KEY,
  company_id       uuid REFERENCES core_company(id),
  shared           boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  codigo           text,
  nome             text NOT NULL,
  conta_despesa_id uuid REFERENCES fin_conta(id),
  conta_receita_id uuid REFERENCES fin_conta(id),
  conta_cmv_id     uuid REFERENCES fin_conta(id),
  conta_estoque_id uuid REFERENCES fin_conta(id),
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
CREATE INDEX catalogo_tipo_produto_company ON catalogo_tipo_produto (company_id);
CREATE UNIQUE INDEX catalogo_tipo_produto_codigo
  ON catalogo_tipo_produto (company_id, codigo) NULLS NOT DISTINCT
  WHERE codigo IS NOT NULL AND deleted_at IS NULL;
ALTER TABLE catalogo_tipo_produto ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_tipo_produto FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_tipo_produto_visibilidade ON catalogo_tipo_produto
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'catalogo.tipo_produto'
                    AND c.record_id = catalogo_tipo_produto.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

-- a lista que antes era fixa no campo, agora como cadastro inicial (vale para todas as empresas)
INSERT INTO catalogo_tipo_produto (id, codigo, nome, hlc, sync_status) VALUES
  (gen_random_uuid(), '00', 'Mercadoria para revenda', 'migracao', 'synced'),
  (gen_random_uuid(), '01', 'Matéria-prima', 'migracao', 'synced'),
  (gen_random_uuid(), '02', 'Embalagem', 'migracao', 'synced'),
  (gen_random_uuid(), '03', 'Produto em processo', 'migracao', 'synced'),
  (gen_random_uuid(), '04', 'Produto acabado', 'migracao', 'synced'),
  (gen_random_uuid(), '05', 'Subproduto', 'migracao', 'synced'),
  (gen_random_uuid(), '06', 'Produto intermediário', 'migracao', 'synced'),
  (gen_random_uuid(), '07', 'Material de uso e consumo', 'migracao', 'synced'),
  (gen_random_uuid(), '08', 'Ativo imobilizado', 'migracao', 'synced'),
  (gen_random_uuid(), '09', 'Serviço', 'migracao', 'synced'),
  (gen_random_uuid(), '10', 'Outros insumos', 'migracao', 'synced'),
  (gen_random_uuid(), '99', 'Outras', 'migracao', 'synced');

ALTER TABLE core_produto ADD COLUMN tipo_produto_id uuid REFERENCES catalogo_tipo_produto(id);

UPDATE core_produto p
   SET tipo_produto_id = t.id
  FROM catalogo_tipo_produto t
 WHERE t.company_id IS NULL
   AND t.codigo = p.tipo_produto;

INSERT INTO catalogo_tipo_produto (id, codigo, nome, hlc, sync_status)
SELECT gen_random_uuid(), p.tipo_produto, 'Tipo ' || p.tipo_produto, 'migracao', 'synced'
  FROM core_produto p
 WHERE p.tipo_produto IS NOT NULL
   AND p.tipo_produto_id IS NULL
 GROUP BY p.tipo_produto;

UPDATE core_produto p
   SET tipo_produto_id = t.id
  FROM catalogo_tipo_produto t
 WHERE t.company_id IS NULL
   AND t.codigo = p.tipo_produto
   AND p.tipo_produto_id IS NULL;

ALTER TABLE core_produto DROP COLUMN tipo_produto;
ALTER TABLE core_produto RENAME COLUMN tipo_produto_id TO tipo_produto;
