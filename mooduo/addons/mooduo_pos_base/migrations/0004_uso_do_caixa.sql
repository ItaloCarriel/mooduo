-- Um caixa aberto em um computador por vez: quem está usando, quem opera e até quando.
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS em_uso_dispositivo text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS em_uso_operador text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS em_uso_ate timestamptz;
