-- Liga a nota de entrada ao pedido de compra e à fatura que ele gerou.
ALTER TABLE entrada_nota
  ADD COLUMN compra_id uuid REFERENCES compra_pedido(id),
  ADD COLUMN movimento_id uuid REFERENCES fin_movimento(id);
CREATE INDEX entrada_nota_compra ON entrada_nota (compra_id);
