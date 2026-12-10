-- Faixas visuais de produto: uma por SKU publicado, com paleta controlada.
CREATE TABLE ecommerce_faixa_produto (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL,
    rotulo text NOT NULL CHECK (char_length(rotulo) BETWEEN 1 AND 40),
    cor text NOT NULL CHECK (cor IN ('verde', 'azul', 'amarelo', 'vermelho', 'roxo', 'cinza')),
    ativo boolean NOT NULL DEFAULT true,
    UNIQUE (company_id, id), UNIQUE (company_id, nome)
);
CREATE TABLE ecommerce_faixa_vinculo (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    faixa_id uuid NOT NULL, produto_id uuid NOT NULL REFERENCES core_produto(id) ON DELETE CASCADE,
    ativo boolean NOT NULL DEFAULT true,
    FOREIGN KEY (company_id, faixa_id) REFERENCES ecommerce_faixa_produto(company_id, id) ON DELETE CASCADE,
    UNIQUE (company_id, produto_id)
);
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['ecommerce_faixa_produto', 'ecommerce_faixa_vinculo'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY ecommerce_company ON %I USING (company_id = ANY(mooduo_allowed_companies())) '
                       'WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t);
    END LOOP;
END $$;
