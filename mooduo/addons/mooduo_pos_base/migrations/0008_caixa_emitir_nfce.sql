-- Emitir NFC-e ao finalizar a venda, por caixa (SM-40). Só acrescenta.
-- * empresa: segue a configuração da empresa (pdv.emitir_nfce). É o padrão, e os caixas que já existem ficam assim:
--   nada muda para eles.
-- * sim / nao: vale só para este caixa e vence a configuração da empresa.
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS emitir_nfce text NOT NULL DEFAULT 'empresa';
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fin_caixa_emitir_nfce_check') THEN
    ALTER TABLE fin_caixa ADD CONSTRAINT fin_caixa_emitir_nfce_check CHECK (emitir_nfce IN ('empresa', 'sim', 'nao'));
  END IF;
END $$;
