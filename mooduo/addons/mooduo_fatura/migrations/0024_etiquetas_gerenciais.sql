-- Etiquetas gerenciais (N:N) em pedidos de venda e de compra, e em faturas/lançamentos.
CREATE TABLE IF NOT EXISTS venda_pedido_etiqueta (
  pedido_id   uuid NOT NULL REFERENCES venda_pedido(id) ON DELETE CASCADE,
  etiqueta_id uuid NOT NULL REFERENCES etiqueta_gerencial(id) ON DELETE CASCADE,
  PRIMARY KEY (pedido_id, etiqueta_id)
);
CREATE TABLE IF NOT EXISTS compra_pedido_etiqueta (
  pedido_id   uuid NOT NULL REFERENCES compra_pedido(id) ON DELETE CASCADE,
  etiqueta_id uuid NOT NULL REFERENCES etiqueta_gerencial(id) ON DELETE CASCADE,
  PRIMARY KEY (pedido_id, etiqueta_id)
);
CREATE TABLE IF NOT EXISTS fin_movimento_etiqueta (
  movimento_id uuid NOT NULL REFERENCES fin_movimento(id) ON DELETE CASCADE,
  etiqueta_id  uuid NOT NULL REFERENCES etiqueta_gerencial(id) ON DELETE CASCADE,
  PRIMARY KEY (movimento_id, etiqueta_id)
);
