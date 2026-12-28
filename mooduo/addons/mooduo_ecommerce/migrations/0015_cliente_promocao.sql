-- Vínculo administrativo de uma conta da loja a um cadastro ERP para condições comerciais.
-- Não concede acesso ao portal ERP nem casa cadastros automaticamente pelo e-mail.
CREATE TABLE ecommerce_cliente_parceiro (
    company_id uuid NOT NULL,
    site_id uuid NOT NULL,
    cliente_id uuid NOT NULL,
    parceiro_id uuid NOT NULL REFERENCES core_parceiro(id) ON DELETE RESTRICT,
    vinculado_por uuid NOT NULL REFERENCES core_user(id) ON DELETE RESTRICT,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, site_id, cliente_id),
    FOREIGN KEY (company_id, site_id, cliente_id)
      REFERENCES ecommerce_cliente(company_id, site_id, id) ON DELETE CASCADE
);
ALTER TABLE ecommerce_cliente_parceiro ENABLE ROW LEVEL SECURITY;
ALTER TABLE ecommerce_cliente_parceiro FORCE ROW LEVEL SECURITY;
CREATE POLICY ecommerce_cliente_parceiro_empresa ON ecommerce_cliente_parceiro
    USING (company_id=ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id=ANY(mooduo_allowed_companies()) AND EXISTS (
        SELECT 1 FROM core_parceiro p
        WHERE p.id=ecommerce_cliente_parceiro.parceiro_id
          AND p.company_id=ecommerce_cliente_parceiro.company_id
    ));
