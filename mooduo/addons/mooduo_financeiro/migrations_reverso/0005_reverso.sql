-- Reverso da 0005_adiantamentos_tipo.sql: devolve tipo e grupo interno guardados em fin_mig_0005_bkp
-- e tira a migração do registro. Rodar só à mão, numa cópia primeiro.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

UPDATE fin_conta c
   SET tipo = b.valor_antigo
  FROM fin_mig_0005_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'tipo';
UPDATE fin_conta c
   SET grupo_interno = b.valor_antigo
  FROM fin_mig_0005_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'grupo_interno';
DROP TABLE IF EXISTS fin_mig_0005_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_financeiro' AND filename = '0005_adiantamentos_tipo.sql';
