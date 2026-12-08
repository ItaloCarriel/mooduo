-- Plano contábil, Etapa 3 (E2): adiantamentos fora do Ativo de caixa, só tipos.
-- 1.1.02.004.002 a .007 (adiantamentos pagos) passam de asset_cash a asset_current;
-- 2.1.01.002.001 (adiantamento de clientes) passa de asset_cash a liability_current, salvo se tiver saldo
-- devedor em alguma empresa (indício de uso errado): fica como está e sai num NOTICE para o Contador.
-- Só as contas compartilhadas; as cópias por empresa vão por `python -m mooduo contabil tipos --empresa`.
-- Idempotente (só onde o tipo ainda é asset_cash). Reverso: migrations_reverso/0005_reverso.sql.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS fin_mig_0005_bkp (
  tabela       text NOT NULL,
  id           uuid NOT NULL,
  coluna       text NOT NULL,
  valor_antigo text,
  valor_novo   text,
  motivo       text,
  usuario_id   uuid,
  migrado_em   timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE
  r record;
  novo text;
  interno text;
BEGIN
  FOR r IN
    SELECT c.id, c.codigo, c.tipo, c.grupo_interno
      FROM fin_conta c
     WHERE c.company_id IS NULL AND c.tipo = 'asset_cash'
       AND c.codigo IN ('1.1.02.004.002', '1.1.02.004.003', '1.1.02.004.004', '1.1.02.004.005',
                        '1.1.02.004.006', '1.1.02.004.007', '2.1.01.002.001')
  LOOP
    IF r.codigo = '2.1.01.002.001' THEN
      IF EXISTS (
        SELECT 1 FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE l.conta_id = r.id AND m.estado = 'lancado'
         GROUP BY m.company_id HAVING SUM(l.debito - l.credito) > 0
      ) THEN
        RAISE NOTICE 'conta % fica como está: saldo devedor em alguma empresa (decisão do Contador)', r.codigo;
        CONTINUE;
      END IF;
      novo := 'liability_current';
      interno := 'passivo';
    ELSE
      novo := 'asset_current';
      interno := 'ativo';
    END IF;
    INSERT INTO fin_mig_0005_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo) VALUES
      ('fin_conta', r.id, 'tipo', r.tipo, novo, 'Etapa 3 (E2): adiantamento fora do caixa'),
      ('fin_conta', r.id, 'grupo_interno', r.grupo_interno, interno, 'Etapa 3 (E2)');
    UPDATE fin_conta SET tipo = novo, grupo_interno = interno WHERE id = r.id;
  END LOOP;
END $$;
