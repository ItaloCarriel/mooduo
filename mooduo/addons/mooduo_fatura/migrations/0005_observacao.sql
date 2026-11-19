-- Notas do pedido (aba Notas, como no Odoo).
ALTER TABLE venda_pedido ADD COLUMN observacao text;
ALTER TABLE compra_pedido ADD COLUMN observacao text;
