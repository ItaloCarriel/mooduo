-- Pedido: vendedor, desconto do pedido e subtotal por item.
ALTER TABLE venda_pedido
  ADD COLUMN vendedor_id uuid REFERENCES core_parceiro(id),
  ADD COLUMN desconto_percentual numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_percentual >= 0 AND desconto_percentual <= 100);
ALTER TABLE compra_pedido
  ADD COLUMN desconto_percentual numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_percentual >= 0 AND desconto_percentual <= 100);
ALTER TABLE venda_item ADD COLUMN subtotal numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE compra_item ADD COLUMN subtotal numeric(16,2) NOT NULL DEFAULT 0;
UPDATE venda_item SET subtotal = round(quantidade * preco_unitario * (1 - desconto / 100), 2);
UPDATE compra_item SET subtotal = round(quantidade * preco_unitario * (1 - desconto / 100), 2);
