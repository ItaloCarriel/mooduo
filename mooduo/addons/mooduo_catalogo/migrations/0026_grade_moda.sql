CREATE TABLE catalogo_modelo_moda (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL,
    referencia text NOT NULL,
    cores text NOT NULL,
    tamanhos text NOT NULL,
    preco_base numeric(14,2) NOT NULL DEFAULT 0 CHECK (preco_base >= 0),
    ncm_id uuid REFERENCES fiscal_ncm(id),
    ativo boolean NOT NULL DEFAULT true,
    origin_node_id uuid,
    version bigint NOT NULL DEFAULT 1,
    cloud_version bigint,
    hlc text NOT NULL,
    sync_status sync_status NOT NULL DEFAULT 'pending',
    local_created_at timestamptz NOT NULL DEFAULT now(),
    local_updated_at timestamptz NOT NULL DEFAULT now(),
    cloud_synced_at timestamptz,
    UNIQUE (company_id, referencia),
    UNIQUE (company_id, id)
);
ALTER TABLE catalogo_modelo_moda ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_modelo_moda FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_modelo_moda_empresa ON catalogo_modelo_moda
    USING (company_id = ANY (mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE core_produto
    ADD COLUMN modelo_moda_id uuid,
    ADD COLUMN tamanho_moda text,
    ADD CONSTRAINT core_produto_modelo_moda_fk FOREIGN KEY (company_id, modelo_moda_id)
        REFERENCES catalogo_modelo_moda(company_id, id),
    ADD CONSTRAINT core_produto_grade_moda_check CHECK (
        (modelo_moda_id IS NULL AND tamanho_moda IS NULL)
        OR (modelo_moda_id IS NOT NULL AND company_id IS NOT NULL
            AND cor IS NOT NULL AND btrim(cor) <> '' AND tamanho_moda IS NOT NULL AND btrim(tamanho_moda) <> '')
    );

-- O arquivamento preserva a identidade da peça e seu histórico de venda e estoque.
CREATE UNIQUE INDEX core_produto_combinacao_moda ON core_produto
    (modelo_moda_id, lower(btrim(cor)), lower(btrim(tamanho_moda))) WHERE modelo_moda_id IS NOT NULL;
