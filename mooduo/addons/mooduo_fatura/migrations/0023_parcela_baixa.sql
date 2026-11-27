-- Vínculo da baixa: quanto de cada parcela um pagamento aplicou.
-- O estorno do pagamento usa esta linha para devolver o saldo. Sem ela o lançamento invertido
-- não sabe qual parcela reabrir.

CREATE TABLE fin_parcela_baixa (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  parcela_id      uuid NOT NULL REFERENCES fin_parcela(id) ON DELETE CASCADE,
  pagamento_id    uuid NOT NULL REFERENCES fin_movimento(id),
  linha_id        uuid REFERENCES fin_movimento_linha(id) ON DELETE SET NULL,
  valor           numeric(16,2) NOT NULL CHECK (valor > 0),
  estornada       boolean NOT NULL DEFAULT false,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  cloud_version   bigint,
  hlc             text NOT NULL DEFAULT '',
  sync_status     sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at timestamptz
);
CREATE INDEX fin_parcela_baixa_pagamento ON fin_parcela_baixa (pagamento_id) WHERE NOT estornada;
CREATE INDEX fin_parcela_baixa_parcela ON fin_parcela_baixa (parcela_id);

ALTER TABLE fin_parcela_baixa ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_parcela_baixa FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_parcela_baixa_company ON fin_parcela_baixa;
CREATE POLICY fin_parcela_baixa_company ON fin_parcela_baixa
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
