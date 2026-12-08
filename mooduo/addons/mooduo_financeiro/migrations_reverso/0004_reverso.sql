-- Reverso da 0004_compensacao_fora_balanco.sql: devolve os valores guardados em fin_mig_0004_bkp
-- e tira a migração do registro, para ela poder rodar de novo. Rodar só à mão, numa cópia primeiro.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

UPDATE fin_conta c
   SET tipo = b.valor_antigo
  FROM fin_mig_0004_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'tipo';
UPDATE fin_conta c
   SET grupo_interno = b.valor_antigo
  FROM fin_mig_0004_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'grupo_interno';
UPDATE fin_conta c
   SET traz_saldo_inicial = b.valor_antigo::boolean
  FROM fin_mig_0004_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'traz_saldo_inicial';
UPDATE fin_conta c
   SET conciliavel = b.valor_antigo::boolean
  FROM fin_mig_0004_bkp b
 WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'conciliavel';
DROP TABLE IF EXISTS fin_mig_0004_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_financeiro' AND filename = '0004_compensacao_fora_balanco.sql';
