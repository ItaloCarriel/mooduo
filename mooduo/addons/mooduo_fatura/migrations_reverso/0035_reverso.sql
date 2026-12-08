-- Reverso da 0035_rastro_titulos_bkp_rls.sql. Rodar só à mão, numa cópia primeiro.
DROP POLICY IF EXISTS fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp;
ALTER TABLE fin_mig_0034_bkp NO FORCE ROW LEVEL SECURITY;
ALTER TABLE fin_mig_0034_bkp DISABLE ROW LEVEL SECURITY;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fatura' AND filename = '0035_rastro_titulos_bkp_rls.sql';
