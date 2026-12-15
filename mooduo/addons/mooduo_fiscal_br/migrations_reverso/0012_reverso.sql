-- Reverso da 0012_parametro.sql. Rodar só à mão, numa cópia primeiro. Apaga os parâmetros fiscais com vigência
-- (inclusive os que o Fiscal tenha cadastrado depois); o PDV volta a não exigir identificação por valor.
DROP TABLE IF EXISTS fiscal_parametro;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0012_parametro.sql';
