-- Reverso da 0020_usuario_foto.sql. Rodar só à mão, numa cópia primeiro.
ALTER TABLE core_user DROP COLUMN IF EXISTS foto;
DELETE FROM mooduo_migration WHERE module = 'mooduo_core' AND filename = '0020_usuario_foto.sql';
