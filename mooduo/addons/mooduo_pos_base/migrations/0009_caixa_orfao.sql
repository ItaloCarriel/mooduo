-- Caixa aberto num computador perdido (caixa órfão): o gerente transfere para outro computador ou fecha de qualquer
-- um. A ação fica no histórico do caixa (pos_log) com o novo tipo 'computador'. Só acrescenta um valor permitido.
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'pos_log'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%suprimento%' LOOP
    EXECUTE format('ALTER TABLE pos_log DROP CONSTRAINT %I', r.conname);
  END LOOP;
  ALTER TABLE pos_log ADD CONSTRAINT pos_log_tipo_check CHECK (tipo IN (
    'cancelamento', 'desconto', 'sangria', 'suprimento', 'abertura', 'fechamento', 'recebimento', 'transferencia',
    'computador'));
END $$;
