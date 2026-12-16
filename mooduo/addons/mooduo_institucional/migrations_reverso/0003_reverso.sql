-- Reverso da 0003_imagens_do_site.sql. Rodar só à mão, numa cópia primeiro. Apaga as imagens enviadas: não há como
-- recuperar depois. Exporte antes em base real. Os blocos com imagem ficam sem imagem após o reverso.
DROP TABLE IF EXISTS inst_imagem;

DELETE FROM mooduo_migration WHERE module = 'mooduo_institucional' AND filename = '0003_imagens_do_site.sql';
