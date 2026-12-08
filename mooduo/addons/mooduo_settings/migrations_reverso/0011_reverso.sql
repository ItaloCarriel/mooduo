-- Reverso da 0011_sequencia_movimento_no.sql: devolve prefixo e próximo número pelo _bkp.
-- Rodar só à mão, numa cópia primeiro. Lançamentos já numerados com {no} não mudam.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
UPDATE settings_sequencia s SET prefixo = b.valor_antigo
  FROM settings_mig_0011_bkp b WHERE b.tabela = 'settings_sequencia' AND b.id = s.id AND b.coluna = 'prefixo';
UPDATE settings_sequencia s SET proximo = b.valor_antigo::int
  FROM settings_mig_0011_bkp b WHERE b.tabela = 'settings_sequencia' AND b.id = s.id AND b.coluna = 'proximo';
DROP TABLE IF EXISTS settings_mig_0011_bkp;
DELETE FROM mooduo_migration WHERE module = 'mooduo_settings' AND filename = '0011_sequencia_movimento_no.sql';
