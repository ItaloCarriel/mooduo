-- O terminal de varejo tira a mercadoria de um ponto de estoque.
-- A baixa e o estorno apontam para o movimento já existente (estoque.movimento).

ALTER TABLE fin_caixa
  ADD COLUMN ponto_estoque_id uuid REFERENCES estoque_ponto(id);

ALTER TABLE pos_venda_item
  ADD COLUMN movimento_estoque_id uuid REFERENCES estoque_movimento(id);

CREATE INDEX pos_venda_item_movimento ON pos_venda_item (movimento_estoque_id)
  WHERE movimento_estoque_id IS NOT NULL;
