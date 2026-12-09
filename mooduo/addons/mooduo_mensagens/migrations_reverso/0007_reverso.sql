-- Reverso da 0007_chat_acoes.sql. Rodar só à mão, numa cópia primeiro. Apaga as mensagens diretas (e o que é delas),
-- reações, favoritas, presença, fixadas e silenciados.
DELETE FROM msg_notificacao WHERE mensagem_id IN (
  SELECT m.id FROM msg_mensagem m JOIN msg_fio f ON f.id = m.fio_id
   WHERE f.modelo = 'msg.canal' AND f.registro_id IN (SELECT id FROM msg_canal WHERE tipo = 'direto'));
DELETE FROM msg_anexo WHERE fio_id IN (
  SELECT id FROM msg_fio WHERE modelo = 'msg.canal' AND registro_id IN (SELECT id FROM msg_canal WHERE tipo = 'direto'));
DELETE FROM msg_seguidor WHERE fio_id IN (
  SELECT id FROM msg_fio WHERE modelo = 'msg.canal' AND registro_id IN (SELECT id FROM msg_canal WHERE tipo = 'direto'));
DELETE FROM msg_mensagem WHERE fio_id IN (
  SELECT id FROM msg_fio WHERE modelo = 'msg.canal' AND registro_id IN (SELECT id FROM msg_canal WHERE tipo = 'direto'));
DELETE FROM msg_fio WHERE modelo = 'msg.canal' AND registro_id IN (SELECT id FROM msg_canal WHERE tipo = 'direto');
DELETE FROM msg_canal WHERE tipo = 'direto';

DROP TABLE IF EXISTS msg_presenca;
DROP TABLE IF EXISTS msg_favorita;
DROP TABLE IF EXISTS msg_reacao;
ALTER TABLE msg_seguidor DROP COLUMN IF EXISTS silenciado;
DROP INDEX IF EXISTS msg_mensagem_fixadas;
ALTER TABLE msg_mensagem DROP COLUMN IF EXISTS fixada_por;
ALTER TABLE msg_mensagem DROP COLUMN IF EXISTS fixada_em;
DROP INDEX IF EXISTS msg_canal_nome;
ALTER TABLE msg_canal DROP CONSTRAINT IF EXISTS msg_canal_nome_check;
UPDATE msg_canal SET nome = 'Canal ' || left(id::text, 8) WHERE nome IS NULL;
ALTER TABLE msg_canal ALTER COLUMN nome SET NOT NULL;
ALTER TABLE msg_canal ADD CONSTRAINT msg_canal_nome_check CHECK (btrim(nome) <> '');
CREATE UNIQUE INDEX msg_canal_nome ON msg_canal (company_id, lower(btrim(nome))) WHERE ativo;
ALTER TABLE msg_canal DROP COLUMN IF EXISTS tipo;
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0007%';
