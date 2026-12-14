-- Reverso da 0018_assinatura_usuario.sql. Rodar só à mão, numa cópia primeiro.
ALTER TABLE core_user DROP COLUMN IF EXISTS assinatura;
DELETE FROM mooduo_migration WHERE module = 'mooduo_core' AND filename = '0018_assinatura_usuario.sql';
