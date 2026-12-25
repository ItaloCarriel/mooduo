-- Intenção comercial de brinde, separada do desconto monetário.
-- Não é estoque reservado nem documento fiscal. Não habilita oferta nos canais.
CREATE UNIQUE INDEX catalogo_promocao_regra_brinde_identidade
    ON catalogo_promocao_regra(company_id,id,produto_brinde_id);
CREATE TABLE catalogo_promocao_brinde (
    company_id uuid NOT NULL REFERENCES core_company(id),
    uso_id uuid NOT NULL,
    regra_id uuid NOT NULL,
    item text NOT NULL CHECK (length(item) > 0),
    produto_id uuid NOT NULL REFERENCES core_produto(id),
    quantidade_elegivel numeric(16,3) NOT NULL CHECK (quantidade_elegivel > 0),
    quantidade_brinde numeric(16,3) NOT NULL CHECK (quantidade_brinde > 0),
    custo_unitario numeric(16,6) NOT NULL CHECK (custo_unitario > 0),
    PRIMARY KEY(uso_id,regra_id,item),
    FOREIGN KEY(company_id,uso_id) REFERENCES catalogo_promocao_uso(company_id,id),
    FOREIGN KEY(company_id,regra_id,produto_id)
        REFERENCES catalogo_promocao_regra(company_id,id,produto_brinde_id)
);
CREATE INDEX catalogo_promocao_brinde_regra
    ON catalogo_promocao_brinde(company_id,regra_id);
ALTER TABLE catalogo_promocao_brinde ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_promocao_brinde FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_promocao_brinde_company ON catalogo_promocao_brinde
    USING (company_id = ANY (mooduo_allowed_companies()))
    WITH CHECK (
        company_id = ANY (mooduo_allowed_companies())
        AND EXISTS (SELECT 1 FROM core_produto p WHERE p.id=produto_id
                    AND (p.company_id IS NULL OR p.company_id=catalogo_promocao_brinde.company_id))
    );
