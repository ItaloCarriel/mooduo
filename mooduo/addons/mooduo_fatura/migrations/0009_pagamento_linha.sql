-- Linha a pagar / a receber: guarda o lançamento de pagamento que a baixou.
ALTER TABLE fin_movimento_linha ADD COLUMN pagamento_id uuid REFERENCES fin_movimento(id) ON DELETE SET NULL;
