-- Conta analítica automática: o pedido de venda ganha uma, distribuída aos itens e herdada pela fatura e suas linhas.
CREATE TABLE IF NOT EXISTS fin_analitica (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  venda_id    uuid REFERENCES venda_pedido(id) ON DELETE SET NULL,
  ativo       boolean NOT NULL DEFAULT true
);
ALTER TABLE fin_analitica ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_analitica FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_analitica_company ON fin_analitica
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE venda_pedido ADD COLUMN IF NOT EXISTS analitica_id uuid REFERENCES fin_analitica(id);
ALTER TABLE venda_item ADD COLUMN IF NOT EXISTS analitica_id uuid REFERENCES fin_analitica(id);
ALTER TABLE fin_movimento ADD COLUMN IF NOT EXISTS analitica_id uuid REFERENCES fin_analitica(id);
ALTER TABLE fin_movimento_linha ADD COLUMN IF NOT EXISTS analitica_id uuid REFERENCES fin_analitica(id);
CREATE INDEX IF NOT EXISTS fin_movimento_linha_analitica ON fin_movimento_linha (analitica_id);
