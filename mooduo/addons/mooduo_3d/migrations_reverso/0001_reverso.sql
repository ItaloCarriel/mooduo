-- Reverso da 0001_3d.sql. Rodar só à mão, numa cópia primeiro. Apaga categorias, modelos, versões, ajustes salvos,
-- projetos, arquivos e exportações do Personalizador 3D: não há como recuperar depois. Os arquivos em msg_arquivo ficam.
DROP TABLE IF EXISTS m3d_exportacao;
DROP TABLE IF EXISTS m3d_ativo;
DROP TABLE IF EXISTS m3d_projeto;
DROP TABLE IF EXISTS m3d_variante;
DROP TABLE IF EXISTS m3d_modelo_oculto;
DROP TABLE IF EXISTS m3d_preset;
DROP TABLE IF EXISTS m3d_parametro;
ALTER TABLE IF EXISTS m3d_modelo DROP CONSTRAINT IF EXISTS m3d_modelo_versao_publicada_fk;
DROP TABLE IF EXISTS m3d_modelo_versao;
DROP TABLE IF EXISTS m3d_modelo;
DROP TABLE IF EXISTS m3d_categoria;
DROP FUNCTION IF EXISTS m3d_exportacao_imutavel();
DROP FUNCTION IF EXISTS m3d_parametro_imutavel();
DROP FUNCTION IF EXISTS m3d_versao_imutavel();
DROP FUNCTION IF EXISTS m3d_confere_empresa();

DELETE FROM acesso_grupo WHERE categoria = 'personalizador_3d' AND nome = 'Curador Mooduo';
DELETE FROM mooduo_migration WHERE module = 'mooduo_3d' AND filename = '0001_3d.sql';
