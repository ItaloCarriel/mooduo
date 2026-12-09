-- Reverso da 0001_locacao.sql. Rodar só à mão, numa cópia primeiro. Apaga os bens, cláusulas, modelos, contratos e fotos
-- da locação: não há como recuperar depois. Os movimentos de estoque que a locação lançou (origem 'locacao') ficam no
-- estoque, como histórico.
DROP TRIGGER IF EXISTS loc_contrato_clausula_imutavel ON loc_contrato_clausula;
DROP FUNCTION IF EXISTS loc_clausula_imutavel();
DROP TRIGGER IF EXISTS loc_item_nao_apaga ON loc_contrato_item;
DROP FUNCTION IF EXISTS loc_item_nao_apaga();
DROP TRIGGER IF EXISTS loc_item_trava ON loc_contrato_item;
DROP FUNCTION IF EXISTS loc_item_trava();

DROP TABLE IF EXISTS loc_foto;
DROP TABLE IF EXISTS loc_contrato_clausula;
DROP TABLE IF EXISTS loc_contrato_item;
DROP TABLE IF EXISTS loc_contrato;
DROP TABLE IF EXISTS loc_modelo_secao;
DROP TABLE IF EXISTS loc_modelo;
DROP TABLE IF EXISTS loc_secao_clausula;
DROP TABLE IF EXISTS loc_clausula;
DROP TABLE IF EXISTS loc_secao;
DROP TABLE IF EXISTS loc_bem;

DELETE FROM mooduo_migration WHERE module = 'mooduo_locacao' AND filename = '0001_locacao.sql';
