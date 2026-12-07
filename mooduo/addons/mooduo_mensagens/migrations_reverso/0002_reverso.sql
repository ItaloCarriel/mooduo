-- Reverso da 0002_historico_os.sql. Rodar só à mão, numa cópia primeiro.
-- Tira as cópias do histórico da O.S. do fio genérico; svc_evento e svc_anexo (o original) não são tocados.
DELETE FROM msg_anexo WHERE origem_modelo = 'svc.anexo';
DELETE FROM msg_mensagem WHERE origem_modelo IN ('svc.evento', 'svc.anexo');
DELETE FROM msg_arquivo q WHERE NOT EXISTS (SELECT 1 FROM msg_anexo x WHERE x.arquivo_id = q.id);
DROP FUNCTION IF EXISTS msg_conferir_legado_servicos();
DROP FUNCTION IF EXISTS msg_migrar_legado_servicos(uuid);
DELETE FROM mooduo_migration WHERE module = 'mooduo_mensagens' AND version LIKE '0002%';
