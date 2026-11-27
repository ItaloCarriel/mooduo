-- Ajuste manual de estoque: o motivo do ajuste é obrigatório e decide a contabilização.
--   erro_contagem, perda_quebra, vencimento, roubo_furto, consumo_interno, sobra
-- Lançamentos antigos ficam como estão (a obrigatoriedade vale só para linhas novas: NOT VALID).
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS motivo_ajuste text;
ALTER TABLE estoque_movimento DROP CONSTRAINT IF EXISTS estoque_movimento_motivo_ajuste_ck;
ALTER TABLE estoque_movimento ADD CONSTRAINT estoque_movimento_motivo_ajuste_ck
  CHECK (motivo_ajuste IS NULL OR motivo_ajuste IN
         ('erro_contagem', 'perda_quebra', 'vencimento', 'roubo_furto', 'consumo_interno', 'sobra'));
ALTER TABLE estoque_movimento DROP CONSTRAINT IF EXISTS estoque_movimento_ajuste_exige_motivo_ck;
ALTER TABLE estoque_movimento ADD CONSTRAINT estoque_movimento_ajuste_exige_motivo_ck
  CHECK (motivo IS DISTINCT FROM 'ajuste' OR motivo_ajuste IS NOT NULL) NOT VALID;
CREATE INDEX IF NOT EXISTS estoque_movimento_motivo_ajuste ON estoque_movimento (company_id, motivo_ajuste)
  WHERE motivo_ajuste IS NOT NULL;
