-- Reverso da 0019_desconto_maximo_usuario.sql. Rodar só à mão, numa cópia primeiro.
ALTER TABLE core_user DROP COLUMN IF EXISTS desconto_maximo_percentual;
DELETE FROM mooduo_migration WHERE module = 'mooduo_core' AND filename = '0019_desconto_maximo_usuario.sql';
