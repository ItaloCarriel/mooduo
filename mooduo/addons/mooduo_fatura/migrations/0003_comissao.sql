-- Comissão do vendedor no pedido de venda (percentual sobre o valor final).
ALTER TABLE venda_pedido
  ADD COLUMN comissao_percentual numeric(8,4) NOT NULL DEFAULT 0 CHECK (comissao_percentual >= 0 AND comissao_percentual <= 100);
