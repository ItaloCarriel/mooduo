-- Reverso da 0004_planos.sql. Rodar só à mão, numa cópia primeiro. As atividades criadas por planos ficam (sem o vínculo).
ALTER TABLE IF EXISTS msg_atividade DROP CONSTRAINT IF EXISTS msg_atividade_plano_execucao_fk;
ALTER TABLE IF EXISTS msg_atividade DROP CONSTRAINT IF EXISTS msg_atividade_plano_passo_fk;
UPDATE msg_atividade SET plano_execucao_id = NULL, plano_passo_id = NULL WHERE plano_execucao_id IS NOT NULL OR plano_passo_id IS NOT NULL;
DROP TABLE IF EXISTS msg_plano_execucao;
DROP TABLE IF EXISTS msg_plano_passo;
DROP TABLE IF EXISTS msg_plano;
DELETE FROM settings_value WHERE key = 'mensagens.planos_por_situacao';
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0004%';
