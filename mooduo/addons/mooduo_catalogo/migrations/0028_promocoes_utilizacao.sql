-- Reserva e consumo de campanhas. Somente serviços internos dos canais gravam.
CREATE TABLE catalogo_promocao_uso (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES core_company(id),
    canal text NOT NULL CHECK (canal IN ('pdv','vendas','ecommerce')),
    referencia text NOT NULL CHECK (length(referencia) BETWEEN 1 AND 200),
    impressao text NOT NULL CHECK (length(impressao) = 64),
    estado text NOT NULL CHECK (estado IN ('reservado','confirmado','liberado','estornado')),
    bruto numeric(16,2) NOT NULL CHECK (bruto > 0),
    liquido numeric(16,2) NOT NULL CHECK (liquido > 0 AND liquido <= bruto),
    snapshot jsonb NOT NULL,
    reservado_em timestamptz NOT NULL,
    confirmado_em timestamptz,
    encerrado_em timestamptz,
    UNIQUE(company_id, canal, referencia),
    UNIQUE(company_id,id),
    CHECK ((estado IN ('confirmado','estornado')) = (confirmado_em IS NOT NULL)),
    CHECK ((estado IN ('liberado','estornado')) = (encerrado_em IS NOT NULL))
);
CREATE UNIQUE INDEX catalogo_promocao_regra_empresa_id
    ON catalogo_promocao_regra(company_id,id);
CREATE TABLE catalogo_promocao_consumo (
    company_id uuid NOT NULL REFERENCES core_company(id),
    uso_id uuid NOT NULL,
    regra_id uuid NOT NULL,
    item text NOT NULL,
    quantidade numeric(16,3) NOT NULL CHECK (quantidade > 0),
    desconto numeric(16,2) NOT NULL CHECK (desconto > 0),
    PRIMARY KEY(uso_id,regra_id,item),
    FOREIGN KEY(company_id,uso_id) REFERENCES catalogo_promocao_uso(company_id,id),
    FOREIGN KEY(company_id,regra_id) REFERENCES catalogo_promocao_regra(company_id,id)
);
CREATE INDEX catalogo_promocao_consumo_regra
    ON catalogo_promocao_consumo(company_id,regra_id);
CREATE INDEX catalogo_promocao_uso_relatorio
    ON catalogo_promocao_uso(company_id,estado,confirmado_em);
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['catalogo_promocao_uso','catalogo_promocao_consumo'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
        EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',t || '_company',t);
    END LOOP;
END $$;
