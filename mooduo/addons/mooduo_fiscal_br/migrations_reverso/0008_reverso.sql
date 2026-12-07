-- Reverso da 0008_data_cancelamento.sql: remove índice, constraints e as duas colunas, e tira a migração do registro.
-- Rodar só à mão, numa cópia primeiro. A 0008 (backfill) precisa ser revertida antes, se tiver sido aplicada.
DROP INDEX IF EXISTS fiscal_emitido_cancelamento;
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_dcanc_situacao_check;
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_dcanc_emissao_check;
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_dcanc_par_check;
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_dcanc_origem_check;
ALTER TABLE fiscal_emitido DROP COLUMN IF EXISTS data_cancelamento_origem;
ALTER TABLE fiscal_emitido DROP COLUMN IF EXISTS data_cancelamento;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0008_data_cancelamento.sql';
