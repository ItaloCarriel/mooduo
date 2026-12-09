-- Reverso da 0005_canais.sql. Rodar só à mão, numa cópia primeiro. Apaga os canais e as mensagens deles.
DELETE FROM msg_notificacao WHERE mensagem_id IN (
  SELECT m.id FROM msg_mensagem m JOIN msg_fio f ON f.id = m.fio_id WHERE f.modelo = 'msg.canal');
DELETE FROM msg_anexo WHERE fio_id IN (SELECT id FROM msg_fio WHERE modelo = 'msg.canal');
DELETE FROM msg_seguidor WHERE fio_id IN (SELECT id FROM msg_fio WHERE modelo = 'msg.canal');
DELETE FROM msg_mensagem WHERE fio_id IN (SELECT id FROM msg_fio WHERE modelo = 'msg.canal');
DELETE FROM msg_fio WHERE modelo = 'msg.canal';
DELETE FROM msg_modelo WHERE modelo = 'msg.canal';
DROP INDEX IF EXISTS msg_mensagem_mencionados;
DROP INDEX IF EXISTS msg_mensagem_fio_recentes;
ALTER TABLE msg_mensagem DROP COLUMN IF EXISTS mencionados;
DROP TABLE IF EXISTS msg_canal;
DELETE FROM settings_value WHERE key = 'mensagens.chat_canais';
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0005%';
