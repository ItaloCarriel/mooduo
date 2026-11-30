-- Controle de caixa, fase 2. Só acrescenta.
-- * taxa_servico: parte do pagamento da comanda que é taxa de serviço (fora da fatura e da NFC-e). O relatório do
--   turno separa a taxa da venda; o lançamento da receita da taxa é auto:taxa_servico_comanda:<comanda>.
-- * juros e multa: parte do recebimento de título vencido que é encargo por atraso (o resto é o principal).
-- * desconto_encargos: quanto dos juros e da multa calculados o caixa dispensou (desconto ou isenção, com permissão).
ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS taxa_servico numeric(14, 2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS juros numeric(14, 2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS multa numeric(14, 2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS desconto_encargos numeric(14, 2) NOT NULL DEFAULT 0;
