-- Venda feita offline: hora real da venda (registro do caixa; a NFC-e da venda recuperada sai com a hora atual e esta
-- data no infCpl), venda recuperada de sessão já fechada (aceita, ligada à sessão em que aconteceu, aprovação do gerente) e pendência fiscal visível.
-- Plano PDV, etapas E5/E6 (pdv_web.py:828-834 e pos_retail/servico.py:648-650).
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS vendida_em timestamptz;
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS recuperada_de_sessao_id uuid REFERENCES fin_sessao_caixa(id);
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS recuperada_em timestamptz;
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS conciliacao text CHECK (conciliacao IN ('pendente', 'conciliada'));
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS conciliada_por uuid REFERENCES core_user(id);
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS conciliada_em timestamptz;
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS conciliacao_nota text;
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS pendencia_fiscal text;
CREATE INDEX IF NOT EXISTS pos_venda_conciliacao_pendente ON pos_venda (company_id, recuperada_em)
  WHERE conciliacao = 'pendente';
