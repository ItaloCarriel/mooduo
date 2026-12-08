-- Reverso da 0034_rastro_titulos_bkp.sql. Antes, em cada empresa:
--   python -m mooduo contabil titulos-reverter --empresa <id> --aplicar --por <quem>
-- Depois, se quiser tirar a tabela de backup (só quando nada mais depender dela). Rodar só à mão, numa cópia primeiro.
DROP TABLE IF EXISTS fin_mig_0034_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fatura' AND filename = '0034_rastro_titulos_bkp.sql';
