-- Reverso da 0002_editor_do_site.sql. Rodar só à mão, numa cópia primeiro. Apaga as páginas e o tema do site: não há
-- como recuperar depois. Exporte antes em base real.
DROP TABLE IF EXISTS inst_pagina;
ALTER TABLE inst_dados DROP CONSTRAINT IF EXISTS inst_dados_tema_objeto;
ALTER TABLE inst_dados DROP COLUMN IF EXISTS tema;

DELETE FROM mooduo_migration WHERE module = 'mooduo_institucional' AND filename = '0002_editor_do_site.sql';
