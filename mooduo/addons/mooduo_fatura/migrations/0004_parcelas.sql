-- Forma e condição de pagamento nos pedidos; parcelas da fatura.
ALTER TABLE venda_pedido
  ADD COLUMN forma_pagamento_id uuid REFERENCES pgto_forma(id),
  ADD COLUMN condicao_id uuid REFERENCES pgto_condicao(id);
ALTER TABLE compra_pedido
  ADD COLUMN forma_pagamento_id uuid REFERENCES pgto_forma(id),
  ADD COLUMN condicao_id uuid REFERENCES pgto_condicao(id);
ALTER TABLE fin_movimento
  ADD COLUMN forma_pagamento_id uuid REFERENCES pgto_forma(id),
  ADD COLUMN condicao_id uuid REFERENCES pgto_condicao(id);

CREATE TABLE fin_parcela (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  movimento_id  uuid NOT NULL REFERENCES fin_movimento(id) ON DELETE CASCADE,
  numero        integer NOT NULL DEFAULT 1,
  vencimento    date NOT NULL,
  valor         numeric(16,2) NOT NULL CHECK (valor >= 0),
  forma_id      uuid REFERENCES pgto_forma(id),
  situacao      text NOT NULL DEFAULT 'aberta' CHECK (situacao IN ('aberta', 'paga', 'cancelada'))
);
CREATE INDEX fin_parcela_movimento ON fin_parcela (movimento_id);
CREATE INDEX fin_parcela_vencimento ON fin_parcela (company_id, vencimento) WHERE situacao = 'aberta';
ALTER TABLE fin_parcela ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_parcela FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_parcela_empresa ON fin_parcela USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
