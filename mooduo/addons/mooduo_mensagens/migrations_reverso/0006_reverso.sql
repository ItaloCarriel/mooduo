-- Reverso da 0006_chat_nao_lidas.sql. Rodar só à mão, numa cópia primeiro. Perde só a marca de leitura dos membros.
DROP INDEX IF EXISTS msg_mensagem_fio_recentes;
CREATE INDEX IF NOT EXISTS msg_mensagem_fio_recentes ON msg_mensagem (fio_id, criada_em DESC, id DESC) WHERE apagada_em IS NULL;
ALTER TABLE msg_seguidor DROP COLUMN IF EXISTS lido_ate;
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0006%';
