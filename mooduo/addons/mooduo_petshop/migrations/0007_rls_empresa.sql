-- mooduo_petshop — RLS nas tabelas de vacinas, pacotes, termos e documentos
-- RLS por empresa (segunda barreira atrás da regra de registro do ORM, decisão D4 da arquitetura).
-- Idempotente: pode rodar de novo sem erro. Tabela que não existir é ignorada.
-- Política igual à das tabelas transacionais do PDV e da fatura: só as empresas permitidas na transação
-- (mooduo_allowed_companies(), gravadas pelo ORM com set_config(..., true)).
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'petshop_vacina',
    'petshop_pacote',
    'petshop_pacote_venda',
    'petshop_pacote_uso',
    'petshop_termo',
    'petshop_documento'
  ]
  LOOP
    CONTINUE WHEN to_regclass(t) IS NULL;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;
