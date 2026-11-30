-- Fatura de venda guarda o desconto do pedido (%), para mostrar Subtotal / Desconto / Valor final como no pedido.
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS desconto_percentual numeric(8,4) NOT NULL DEFAULT 0;
