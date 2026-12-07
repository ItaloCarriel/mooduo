-- Reverso da 0009_data_cancelamento_backfill.sql: devolve as datas que o backfill gravou ao valor antigo (nulo),
-- só onde a data ainda é a que o backfill gravou (uma data gravada depois pelo sistema não é desfeita), apaga o
-- _bkp e tira a migração do registro. Rodar só à mão, numa cópia primeiro.
UPDATE fiscal_emitido e
   SET data_cancelamento = b.data_cancelamento_antigo, data_cancelamento_origem = b.data_cancelamento_origem_antigo
  FROM fiscal_mig_0009_bkp b
 WHERE b.emitido_id = e.id
   AND e.data_cancelamento = b.data_cancelamento_novo
   AND e.data_cancelamento_origem = b.data_cancelamento_origem_novo;
DROP TABLE IF EXISTS fiscal_mig_0009_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0009_data_cancelamento_backfill.sql';
