-- A venda paga do caixa gera a fatura de cliente (fin.movimento).
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS movimento_id uuid REFERENCES fin_movimento(id) ON DELETE SET NULL;
