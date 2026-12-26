-- Reverso da 0001_institucional.sql. Rodar só à mão, numa cópia primeiro. Apaga os dados públicos, os ramos, os
-- documentos legais publicados e o histórico de publicações: não há como recuperar depois. Exporte antes em base real.
DROP TRIGGER IF EXISTS inst_publicacao_trava ON inst_publicacao;
DROP FUNCTION IF EXISTS inst_publicacao_trava();
DROP TRIGGER IF EXISTS inst_documento_trava ON inst_documento;
DROP FUNCTION IF EXISTS inst_documento_trava();

DROP TABLE IF EXISTS inst_publicacao;
DROP TABLE IF EXISTS inst_documento;
DROP TABLE IF EXISTS inst_ramo;
DROP TABLE IF EXISTS inst_dados;

DELETE FROM mooduo_migration WHERE module = 'mooduo_institucional' AND filename = '0001_institucional.sql';
