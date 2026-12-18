-- Reverso da 0008_model_chatter.sql. Rodar só à mão, numa cópia primeiro. Apaga as opções dos modelos do Studio
-- (o chatter some das fichas; as mensagens continuam guardadas em msg_fio/msg_mensagem).
UPDATE msg_modelo SET ativo = false WHERE modelo IN (SELECT model FROM studio_model WHERE chatter);
ALTER TABLE studio_model
  DROP COLUMN IF EXISTS lista_bloqueio_email,
  DROP COLUMN IF EXISTS email,
  DROP COLUMN IF EXISTS atividades,
  DROP COLUMN IF EXISTS chatter;
DELETE FROM mooduo_migration WHERE module = 'mooduo_studio' AND filename = '0008_model_chatter.sql';
