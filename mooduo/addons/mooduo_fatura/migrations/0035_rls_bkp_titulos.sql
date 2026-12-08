-- RLS na tabela de backup da correção dos títulos (0034): ela guarda valores antigos de cada empresa e tem company_id,
-- então segue a regra de toda tabela com empresa (tests/test_rls_empresas.py). A gravação e o reverso
-- (rastro_titulos.py) rodam no env da empresa, que é a mesma do company_id gravado.
ALTER TABLE fin_mig_0034_bkp ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_mig_0034_bkp FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp;
CREATE POLICY fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
