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

-- Grupo Curador Mooduo: com pessoas ligadas, só arquiva (as ligações ficam e voltam ao reaplicar a 0001); sem ninguém,
-- apaga. Apagar com gente ligada levaria as ligações junto (ON DELETE CASCADE em acesso_usuario_grupo).
UPDATE acesso_grupo g SET ativo = false
 WHERE g.categoria = 'personalizador_3d' AND g.nome = 'Curador Mooduo'
   AND EXISTS (SELECT 1 FROM acesso_usuario_grupo ug WHERE ug.grupo_id = g.id);
DELETE FROM acesso_grupo g
 WHERE g.categoria = 'personalizador_3d' AND g.nome = 'Curador Mooduo'
   AND NOT EXISTS (SELECT 1 FROM acesso_usuario_grupo ug WHERE ug.grupo_id = g.id);
DELETE FROM mooduo_migration WHERE module = 'mooduo_3d' AND filename = '0001_3d.sql';
