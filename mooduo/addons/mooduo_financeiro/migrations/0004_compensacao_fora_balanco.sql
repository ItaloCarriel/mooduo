-- Plano contábil, Etapa 2 (E1): contas de compensação fora do Balanço.
-- As contas compartilhadas 1.5.01.001.001 e 2.6.01.001.001 passam a off_balance (grupo interno "fora",
-- trazem saldo, não conciliam). Conta com lançamento misto (compensação com outra conta) fica como está
-- e sai num NOTICE: a correção é do Contador, por estorno e lançamento novo (C4).
-- Idempotente (só onde o tipo ainda não é off_balance). Reverso: migrations_reverso/0004_reverso.sql.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS fin_mig_0004_bkp (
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
BEGIN
  FOR r IN
    SELECT c.id, c.codigo, c.tipo, c.grupo_interno, c.traz_saldo_inicial, c.conciliavel
      FROM fin_conta c
     WHERE c.company_id IS NULL
       AND c.codigo IN ('1.5.01.001.001', '2.6.01.001.001')
       AND c.tipo <> 'off_balance'
  LOOP
    IF EXISTS (
      SELECT 1
        FROM fin_movimento_linha l
        JOIN fin_movimento m ON m.id = l.movimento_id
       WHERE l.conta_id = r.id AND m.estado = 'lancado'
         AND EXISTS (SELECT 1 FROM fin_movimento_linha x JOIN fin_conta k ON k.id = x.conta_id
                      WHERE x.movimento_id = m.id AND (x.debito <> 0 OR x.credito <> 0)
                        AND k.grupo_interno IS DISTINCT FROM 'fora'
                        AND k.codigo NOT LIKE '1.5.%' AND k.codigo NOT LIKE '2.6.%')
    ) THEN
      RAISE NOTICE 'conta % fica como está: tem lançamento misto com conta que não é de compensação', r.codigo;
      CONTINUE;
    END IF;
    INSERT INTO fin_mig_0004_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo) VALUES
      ('fin_conta', r.id, 'tipo', r.tipo, 'off_balance', 'Etapa 2 (E1): compensação fora do Balanço'),
      ('fin_conta', r.id, 'grupo_interno', r.grupo_interno, 'fora', 'Etapa 2 (E1)'),
      ('fin_conta', r.id, 'traz_saldo_inicial', r.traz_saldo_inicial::text, 'true', 'Etapa 2 (E1)'),
      ('fin_conta', r.id, 'conciliavel', r.conciliavel::text, 'false', 'Etapa 2 (E1)');
    UPDATE fin_conta
       SET tipo = 'off_balance', grupo_interno = 'fora', traz_saldo_inicial = true, conciliavel = false
     WHERE id = r.id;
  END LOOP;
END $$;
