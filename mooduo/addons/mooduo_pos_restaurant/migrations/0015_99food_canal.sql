-- Preparação da 99Food no restaurante: novo canal de delivery nos pedidos (mesma tela e tabela do iFood e da Delivery Much).
-- O adaptador da 99Food só entra quando o acesso de parceiro for liberado e a documentação restrita for conhecida.

ALTER TABLE rest_ifood_pedido DROP CONSTRAINT rest_ifood_pedido_canal_check;
ALTER TABLE rest_ifood_pedido
  ADD CONSTRAINT rest_ifood_pedido_canal_check CHECK (canal IN ('ifood', 'dmuch', 'food99'));
