-- Cada linha a pagar/a receber aponta para a parcela que ela representa (baixa parcial desconta do saldo da parcela).
ALTER TABLE fin_movimento_linha ADD COLUMN parcela_id uuid REFERENCES fin_parcela(id) ON DELETE SET NULL;

-- Faturas com uma linha por parcela: liga uma a uma, pela ordem.
WITH l AS (
  SELECT id, movimento_id, row_number() OVER (PARTITION BY movimento_id ORDER BY sequencia, id) AS rn,
         count(*) OVER (PARTITION BY movimento_id) AS n
  FROM fin_movimento_linha WHERE tipo_linha = 'contrapartida'),
p AS (
  SELECT id, movimento_id, row_number() OVER (PARTITION BY movimento_id ORDER BY numero, vencimento, id) AS rn,
         count(*) OVER (PARTITION BY movimento_id) AS n
  FROM fin_parcela)
UPDATE fin_movimento_linha ml SET parcela_id = p.id
FROM l JOIN p ON p.movimento_id = l.movimento_id AND p.rn = l.rn AND p.n = l.n
WHERE ml.id = l.id;
