-- Parcelamento: conta do parceiro (a receber / a pagar) e saldo de cada parcela.
ALTER TABLE fin_parcela ADD COLUMN conta_id uuid REFERENCES fin_conta(id);
ALTER TABLE fin_parcela ADD COLUMN saldo numeric(16,2) NOT NULL DEFAULT 0;

UPDATE fin_parcela SET saldo = valor WHERE situacao = 'aberta';

UPDATE fin_parcela p
   SET conta_id = (SELECT l.conta_id FROM fin_movimento_linha l
                    WHERE l.movimento_id = p.movimento_id AND l.tipo_linha = 'contrapartida'
                    ORDER BY l.sequencia LIMIT 1);
