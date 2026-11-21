-- Incremento 8 do restaurante: pedidos da Delivery Much (mesma tela e mesma tabela dos pedidos de delivery).

ALTER TABLE rest_item ADD COLUMN codigo_dmuch text;

ALTER TABLE rest_ifood_pedido
  ADD COLUMN canal text NOT NULL DEFAULT 'ifood' CHECK (canal IN ('ifood', 'dmuch'));
