ALTER TABLE site_site ADD COLUMN checkout_visitante_habilitado boolean NOT NULL DEFAULT false;
ALTER TABLE ecommerce_pedido
  ADD COLUMN rastreio_hash text,
  ADD COLUMN rastreio_expira_em timestamptz,
  ADD CONSTRAINT ecommerce_pedido_rastreio_visitante CHECK (
    (rastreio_hash IS NULL AND rastreio_expira_em IS NULL) OR
    (cliente_loja_id IS NULL AND rastreio_hash IS NOT NULL
     AND rastreio_hash ~ '^[0-9a-f]{64}$' AND rastreio_expira_em IS NOT NULL)
  );
CREATE UNIQUE INDEX ecommerce_pedido_rastreio_visitante_uniq
  ON ecommerce_pedido(company_id, site_id, rastreio_hash) WHERE rastreio_hash IS NOT NULL;
