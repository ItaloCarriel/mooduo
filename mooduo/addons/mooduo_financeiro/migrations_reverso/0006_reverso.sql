-- Reverso da 0006_ativo_nao_circulante.sql: devolve faixas, pais, grupos e tipos guardados em
-- fin_mig_0006_bkp, apaga o grupo criado e a tabela fin_conta_versao, e tira a migração do registro.
-- Rodar só à mão, numa cópia primeiro.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

UPDATE fin_grupo_conta g SET prefixo_inicial = b.valor_antigo
  FROM fin_mig_0006_bkp b WHERE b.tabela = 'fin_grupo_conta' AND b.id = g.id AND b.coluna = 'prefixo_inicial';
UPDATE fin_grupo_conta g SET prefixo_final = b.valor_antigo
  FROM fin_mig_0006_bkp b WHERE b.tabela = 'fin_grupo_conta' AND b.id = g.id AND b.coluna = 'prefixo_final';
UPDATE fin_grupo_conta g SET grupo_pai_id = b.valor_antigo::uuid
  FROM fin_mig_0006_bkp b WHERE b.tabela = 'fin_grupo_conta' AND b.id = g.id AND b.coluna = 'grupo_pai_id';
UPDATE fin_conta c SET grupo_id = b.valor_antigo::uuid
  FROM fin_mig_0006_bkp b WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'grupo_id';
UPDATE fin_conta c SET tipo = b.valor_antigo
  FROM fin_mig_0006_bkp b WHERE b.tabela = 'fin_conta' AND b.id = c.id AND b.coluna = 'tipo';
UPDATE fin_conta SET grupo_id = NULL
 WHERE grupo_id IN (SELECT id FROM fin_mig_0006_bkp WHERE tabela = 'fin_grupo_conta' AND coluna = 'criado');
DELETE FROM fin_grupo_conta
 WHERE id IN (SELECT id FROM fin_mig_0006_bkp WHERE tabela = 'fin_grupo_conta' AND coluna = 'criado');
DROP TABLE IF EXISTS fin_conta_versao;
DROP TABLE IF EXISTS fin_mig_0006_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_financeiro' AND filename = '0006_ativo_nao_circulante.sql';
