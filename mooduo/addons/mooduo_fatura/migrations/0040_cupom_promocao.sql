-- Campanhas do catálogo e cupons monetários de Entregas são independentes.
ALTER TABLE venda_pedido ADD COLUMN cupom_promocao text;
