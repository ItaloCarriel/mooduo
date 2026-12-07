-- Reverso da 0001_mensagens.sql. Rodar só à mão, numa cópia primeiro (rode antes os reversos das migrações seguintes).
-- Apaga só o que o módulo criou. As tabelas do Serviços (svc_evento, svc_anexo) não são tocadas.
DROP TABLE IF EXISTS msg_notificacao;
DROP TABLE IF EXISTS msg_anexo;
DROP TABLE IF EXISTS msg_arquivo;
DROP TABLE IF EXISTS msg_seguidor;
DROP TABLE IF EXISTS msg_mensagem;
DROP TABLE IF EXISTS msg_fio;
DROP TABLE IF EXISTS msg_subtipo;
DROP TABLE IF EXISTS msg_modelo;
DELETE FROM settings_value WHERE key LIKE 'mensagens.%';
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens';
DELETE FROM mooduo_module_state WHERE name = 'mooduo_mensagens';
