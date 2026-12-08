-- Reverso da 0004_venda_offline_recuperada.sql. Rodar só à mão, numa cópia primeiro.
DROP INDEX IF EXISTS pos_venda_conciliacao_pendente;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS pendencia_fiscal;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS conciliacao_nota;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS conciliada_em;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS conciliada_por;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS conciliacao;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS recuperada_em;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS recuperada_de_sessao_id;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS vendida_em;
DELETE FROM mooduo_migration WHERE module = 'mooduo_pos_retail' AND filename = '0004_venda_offline_recuperada.sql';
