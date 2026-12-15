-- Loja: configuração privada por empresa, sem credenciais ou dados de cartão.
CREATE TABLE ecommerce_metodo_entrega (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL, tipo text NOT NULL CHECK (tipo IN ('retirada', 'entrega')),
    valor numeric(14,2) NOT NULL CHECK (valor >= 0 AND (tipo <> 'retirada' OR valor = 0)),
    ativo boolean NOT NULL DEFAULT true,
    UNIQUE (company_id, id), UNIQUE (company_id, nome)
);
CREATE TABLE ecommerce_prefixo_cep (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    metodo_id uuid NOT NULL, prefixo text NOT NULL CHECK (prefixo ~ '^[0-9]{1,8}$'),
    ativo boolean NOT NULL DEFAULT true,
    FOREIGN KEY (company_id, metodo_id) REFERENCES ecommerce_metodo_entrega(company_id, id) ON DELETE CASCADE,
    UNIQUE (company_id, metodo_id, prefixo)
);
CREATE TABLE ecommerce_forma_pagamento (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL, tipo text NOT NULL CHECK (tipo = 'a_combinar'),
    ativo boolean NOT NULL DEFAULT true, UNIQUE (company_id, nome)
);
CREATE TABLE ecommerce_atributo (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL, ativo boolean NOT NULL DEFAULT true,
    UNIQUE (company_id, id), UNIQUE (company_id, nome)
);
CREATE TABLE ecommerce_atributo_valor (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    atributo_id uuid NOT NULL, produto_id uuid NOT NULL REFERENCES core_produto(id) ON DELETE CASCADE,
    valor text NOT NULL, ativo boolean NOT NULL DEFAULT true,
    FOREIGN KEY (company_id, atributo_id) REFERENCES ecommerce_atributo(company_id, id) ON DELETE CASCADE,
    UNIQUE (company_id, produto_id, atributo_id)
);
CREATE TABLE ecommerce_opcao_faixa (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    produto_id uuid NOT NULL REFERENCES core_produto(id) ON DELETE CASCADE,
    minimo integer NOT NULL CHECK (minimo BETWEEN 1 AND 999),
    maximo integer NOT NULL CHECK (maximo BETWEEN minimo AND 999),
    ativo boolean NOT NULL DEFAULT true, UNIQUE (company_id, produto_id)
);
CREATE TABLE ecommerce_lista_preco (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    nome text NOT NULL, padrao boolean NOT NULL DEFAULT false, ativo boolean NOT NULL DEFAULT true,
    UNIQUE (company_id, id), UNIQUE (company_id, nome), CHECK (NOT padrao OR ativo)
);
CREATE UNIQUE INDEX ecommerce_lista_preco_padrao ON ecommerce_lista_preco(company_id) WHERE padrao;
CREATE TABLE ecommerce_preco_produto (
    id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
    lista_id uuid NOT NULL, produto_id uuid NOT NULL REFERENCES core_produto(id) ON DELETE CASCADE,
    valor numeric(14,2) NOT NULL CHECK (valor > 0), ativo boolean NOT NULL DEFAULT true,
    FOREIGN KEY (company_id, lista_id) REFERENCES ecommerce_lista_preco(company_id, id) ON DELETE CASCADE,
    UNIQUE (company_id, lista_id, produto_id)
);
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['ecommerce_metodo_entrega', 'ecommerce_prefixo_cep', 'ecommerce_forma_pagamento',
        'ecommerce_atributo', 'ecommerce_atributo_valor', 'ecommerce_opcao_faixa',
        'ecommerce_lista_preco', 'ecommerce_preco_produto'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY ecommerce_company ON %I USING (company_id = ANY(mooduo_allowed_companies())) '
                       'WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t);
    END LOOP;
END $$;
