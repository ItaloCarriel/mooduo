-- Entrada manual por compra com fornecedor gera título a pagar: o vencimento digitado fica no movimento.
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS vencimento date;
