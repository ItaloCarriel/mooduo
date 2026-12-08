-- Reverso da 0017_no_codigo_numeracao.sql. Rodar só à mão, numa cópia primeiro.
ALTER TABLE core_node DROP COLUMN IF EXISTS codigo_numeracao;
DELETE FROM mooduo_migration WHERE module = 'mooduo_core' AND filename = '0017_no_codigo_numeracao.sql';
