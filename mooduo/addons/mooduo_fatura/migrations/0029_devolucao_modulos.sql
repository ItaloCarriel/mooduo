-- Devolução parcial a partir do pedido ou da fatura (Devolução de Compra e Devolução de Venda).
--   devolucao_de_id    a fatura original (o documento da devolução NÃO leva venda_id/compra_id: ele não é a fatura do pedido)
--   linha_origem_id    o item da fatura original que a linha devolve (a soma devolvida nunca passa do faturado)
--   finalidade_nfe     finalidade da nota fiscal que acompanha: 1 normal, 4 devolução (2 complementar, 3 ajuste)
--   chave_referenciada chave da NF-e original, para a referência (NFref) da nota de devolução
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS devolucao_de_id uuid REFERENCES fin_movimento(id) ON DELETE SET NULL;
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS devolucao_motivo text;
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS finalidade_nfe smallint NOT NULL DEFAULT 1 CHECK (finalidade_nfe IN (1, 2, 3, 4));
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS chave_referenciada text;
ALTER TABLE fin_movimento_linha ADD COLUMN IF NOT EXISTS linha_origem_id uuid REFERENCES fin_movimento_linha(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS fin_movimento_devolucao ON fin_movimento (company_id, devolucao_de_id) WHERE devolucao_de_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS fin_movimento_linha_origem ON fin_movimento_linha (linha_origem_id) WHERE linha_origem_id IS NOT NULL;
