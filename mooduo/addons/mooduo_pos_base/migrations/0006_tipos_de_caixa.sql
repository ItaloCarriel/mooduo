-- Controle de caixa unificado (SM-24): tipo do caixa e recebimento de títulos no caixa. Só acrescenta.
-- * fin_caixa.tipo: pdv (venda com NFC-e), balcao (venda e recebimento de pedidos), recebimento (só títulos),
--   comandas (pagamentos das comandas/pedidos do restaurante) e outros. Caixa que já existe continua PDV.
-- * fin_movimento_caixa: novo tipo 'recebimento' (título a receber pago no caixa), chave contra clique duplo e o
--   lançamento de baixa (fin_movimento) que o recebimento gerou.
-- * pos_log: registra o recebimento.

ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'pdv';
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fin_caixa_tipo_check') THEN
    ALTER TABLE fin_caixa ADD CONSTRAINT fin_caixa_tipo_check
      CHECK (tipo IN ('pdv', 'balcao', 'recebimento', 'comandas', 'outros'));
  END IF;
END $$;

ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS chave text;
ALTER TABLE fin_movimento_caixa ADD COLUMN IF NOT EXISTS baixa_id uuid REFERENCES fin_movimento(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS fin_movimento_caixa_chave ON fin_movimento_caixa (company_id, chave)
  WHERE chave IS NOT NULL;
CREATE INDEX IF NOT EXISTS fin_movimento_caixa_origem ON fin_movimento_caixa (origem_modelo, origem_id)
  WHERE origem_id IS NOT NULL;

-- Troca os CHECKs que listam os tipos (os nomes vêm do PostgreSQL; acha pelo texto da regra).
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'fin_movimento_caixa'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%abertura%' LOOP
    EXECUTE format('ALTER TABLE fin_movimento_caixa DROP CONSTRAINT %I', r.conname);
  END LOOP;
  ALTER TABLE fin_movimento_caixa ADD CONSTRAINT fin_movimento_caixa_tipo_check
    CHECK (tipo IN ('abertura', 'venda', 'recebimento', 'suprimento', 'sangria', 'estorno', 'fechamento'));
  ALTER TABLE fin_movimento_caixa ADD CONSTRAINT fin_movimento_caixa_valor_check
    CHECK ((tipo = 'abertura' AND valor >= 0) OR tipo = 'fechamento'
           OR (tipo IN ('venda', 'recebimento', 'suprimento', 'sangria', 'estorno') AND valor > 0));

  FOR r IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'pos_log'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%suprimento%' LOOP
    EXECUTE format('ALTER TABLE pos_log DROP CONSTRAINT %I', r.conname);
  END LOOP;
  ALTER TABLE pos_log ADD CONSTRAINT pos_log_tipo_check CHECK (tipo IN (
    'cancelamento', 'desconto', 'sangria', 'suprimento', 'abertura', 'fechamento', 'recebimento', 'transferencia'));
END $$;
