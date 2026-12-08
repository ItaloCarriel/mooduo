-- Backup da correção dos títulos (fin_mig_0034_bkp) com RLS por empresa, como as outras tabelas com company_id
-- (test_rls_empresas). O comando `contabil titulos` grava e lê só a empresa do contexto; sem dado mudado aqui.
ALTER TABLE fin_mig_0034_bkp ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_mig_0034_bkp FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp;
CREATE POLICY fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
