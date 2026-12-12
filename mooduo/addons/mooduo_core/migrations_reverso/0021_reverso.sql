-- Reverso da 0021_assinatura_rubrica_usuario.sql. Rodar só à mão, numa cópia primeiro.
ALTER TABLE core_user DROP COLUMN IF EXISTS assinatura_imagem;
DELETE FROM mooduo_migration WHERE module = 'mooduo_core' AND filename = '0021_assinatura_rubrica_usuario.sql';
