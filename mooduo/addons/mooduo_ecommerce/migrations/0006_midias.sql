ALTER TABLE ecommerce_publicacao ADD COLUMN imagem_id uuid REFERENCES site_midia(id) ON DELETE SET NULL;
ALTER TABLE ecommerce_pedido ADD COLUMN online_provedor text
    CHECK (online_provedor IN ('infinitepay','mercado_pago'));
ALTER TABLE ecommerce_infinitepay_checkout ADD CONSTRAINT ecommerce_ip_pedido_empresa
    FOREIGN KEY(company_id,pedido_id) REFERENCES ecommerce_pedido(company_id,id) ON DELETE CASCADE;
ALTER TABLE ecommerce_infinitepay_checkout ADD CONSTRAINT ecommerce_ip_empresa_id UNIQUE(company_id,id);
ALTER TABLE ecommerce_infinitepay_evento ADD CONSTRAINT ecommerce_ip_evento_empresa
    FOREIGN KEY(company_id,checkout_id) REFERENCES ecommerce_infinitepay_checkout(company_id,id) ON DELETE CASCADE;
