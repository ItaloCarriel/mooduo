-- Impressora do cupom por caixa: nome da impressora instalada no Windows do PC do caixa.
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS impressora text;
