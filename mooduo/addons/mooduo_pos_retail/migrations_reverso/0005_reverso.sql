-- Reverso da 0005_cpf_na_nota.sql. Rodar só à mão, numa cópia primeiro. Perde a marca "sem CPF"/"pendente" das vendas.
DROP INDEX IF EXISTS pos_venda_cpf_pendente;
ALTER TABLE pos_venda DROP COLUMN IF EXISTS cpf_situacao;
DELETE FROM mooduo_migration WHERE module = 'mooduo_pos_retail' AND filename = '0005_cpf_na_nota.sql';
