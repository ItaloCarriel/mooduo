-- mooduo_pos_restaurant — RLS nas tabelas do salão, cardápio, comandas, pagamentos e iFood
-- RLS por empresa (segunda barreira atrás da regra de registro do ORM, decisão D4 da arquitetura).
-- Idempotente: pode rodar de novo sem erro. Tabela que não existir é ignorada.
-- Política igual à das tabelas transacionais do PDV e da fatura: só as empresas permitidas na transação
-- (mooduo_allowed_companies(), gravadas pelo ORM com set_config(..., true)).
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'rest_area',
    'rest_categoria',
    'rest_grupo_mod',
    'rest_modificador',
    'rest_item',
    'rest_item_grupo',
    'rest_item_midia',
    'rest_mesa',
    'rest_comanda',
    'rest_comanda_item',
    'rest_pagamento',
    'rest_ifood_pedido',
    'rest_ifood_evento',
    'rest_terminal_op'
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
