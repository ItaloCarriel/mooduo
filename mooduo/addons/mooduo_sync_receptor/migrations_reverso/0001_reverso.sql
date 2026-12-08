-- Reverso da 0001_receptor.sql. Rodar só à mão, numa cópia primeiro (apaga o que o receptor recebeu).
DROP TABLE IF EXISTS receptor_node_codigo;
DROP TABLE IF EXISTS receptor_aggregate_state;
DROP TABLE IF EXISTS receptor_inbox;
DELETE FROM mooduo_migration WHERE module = 'mooduo_sync_receptor';
DELETE FROM mooduo_module_state WHERE name = 'mooduo_sync_receptor';
