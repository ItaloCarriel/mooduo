-- Reverso da 0012_cancelada_data_check.sql: remove o CHECK cancelada <=> data e tira a migracao do registro.
-- Rodar so a mao, numa copia primeiro. Nao altera nenhuma linha.
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_cancelada_data_check;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0012_cancelada_data_check.sql';
