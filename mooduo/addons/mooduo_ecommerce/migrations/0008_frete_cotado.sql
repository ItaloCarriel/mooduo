-- Referência da cotação confirmada, sem contato, credenciais ou ordem de envio.
ALTER TABLE ecommerce_pedido ADD COLUMN IF NOT EXISTS frete_provedor text;
ALTER TABLE ecommerce_pedido ADD COLUMN IF NOT EXISTS frete_referencia text;
