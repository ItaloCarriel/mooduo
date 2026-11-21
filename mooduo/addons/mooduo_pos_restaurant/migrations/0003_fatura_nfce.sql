-- Incremento 4 do restaurante: a comanda fechada vira pedido de venda e fatura; a NFC-e sai da fatura.

ALTER TABLE rest_comanda
  ADD COLUMN consumidor_cpf text,
  ADD COLUMN venda_id       uuid REFERENCES venda_pedido(id) ON DELETE SET NULL,
  ADD COLUMN movimento_id   uuid REFERENCES fin_movimento(id) ON DELETE SET NULL,
  ADD COLUMN fiscal_obs     text;
