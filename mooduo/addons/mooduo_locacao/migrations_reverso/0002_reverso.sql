-- Reverso da 0002_modelos_prontos.sql. Rodar só à mão, numa cópia primeiro. Tira o código de ligação: os modelos, seções
-- e cláusulas que vieram prontos continuam na empresa como cadastros comuns (quem editou não perde nada).

DROP INDEX IF EXISTS loc_modelo_codigo;
DROP INDEX IF EXISTS loc_clausula_codigo;
DROP INDEX IF EXISTS loc_secao_codigo;

ALTER TABLE loc_modelo DROP COLUMN IF EXISTS codigo;
ALTER TABLE loc_clausula DROP COLUMN IF EXISTS codigo;
ALTER TABLE loc_secao DROP COLUMN IF EXISTS codigo;

DELETE FROM mooduo_migration WHERE module = 'mooduo_locacao' AND filename = '0002_modelos_prontos.sql';
