-- Evidência recebida do GET autenticado do pagamento original. Não é uma
-- ordem de estorno nem autorização para desfazer faturamento/estoque.
ALTER TABLE ecommerce_mp_checkout
    ADD COLUMN reembolsado_centavos integer NOT NULL DEFAULT 0,
    ADD COLUMN reembolso_verificado_em timestamptz,
    ADD CONSTRAINT ecommerce_mp_reembolso_valor CHECK (
        reembolsado_centavos BETWEEN 0 AND centavos AND
        ((reembolsado_centavos > 0) = (reembolso_verificado_em IS NOT NULL))
    );
