-- Reverso da 0003_locacao_precos.sql. Rodar só à mão, numa cópia primeiro. Apaga a tabela de preços e as colunas de
-- quantidade, valor, periodicidade e total (dos bens e do contrato): esses valores não voltam depois.
DROP TRIGGER IF EXISTS loc_item_valor_travado ON loc_contrato_item;
DROP FUNCTION IF EXISTS loc_item_valor_travado();

ALTER TABLE loc_contrato_item
  DROP COLUMN IF EXISTS total,
  DROP COLUMN IF EXISTS periodicidade,
  DROP COLUMN IF EXISTS valor_unitario,
  DROP COLUMN IF EXISTS quantidade;
ALTER TABLE loc_contrato DROP COLUMN IF EXISTS total;
DROP TABLE IF EXISTS loc_preco;

DELETE FROM mooduo_migration WHERE module = 'mooduo_locacao' AND filename = '0003_locacao_precos.sql';
