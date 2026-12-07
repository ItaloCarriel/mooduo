-- Reverso da 0003_atividades.sql. Rodar só à mão, numa cópia primeiro. Apaga as atividades e os tipos da empresa.
DROP VIEW IF EXISTS msg_atividade_relatorio;
ALTER TABLE IF EXISTS msg_anexo DROP CONSTRAINT IF EXISTS msg_anexo_atividade_fk;
ALTER TABLE IF EXISTS msg_notificacao DROP CONSTRAINT IF EXISTS msg_notificacao_atividade_fk;
ALTER TABLE IF EXISTS msg_mensagem DROP CONSTRAINT IF EXISTS msg_mensagem_atividade_tipo_fk;
UPDATE msg_anexo SET atividade_id = NULL WHERE atividade_id IS NOT NULL;
DELETE FROM msg_notificacao WHERE atividade_id IS NOT NULL;
UPDATE msg_mensagem SET atividade_tipo_id = NULL WHERE atividade_tipo_id IS NOT NULL;
DROP TABLE IF EXISTS msg_atividade;
DROP TABLE IF EXISTS msg_atividade_tipo;
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0003%';
