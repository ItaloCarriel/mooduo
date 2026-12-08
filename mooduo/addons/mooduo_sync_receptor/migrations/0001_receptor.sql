-- Receptor de sincronização (plano contábil, Etapa 11a, risco 20). Mesmas colunas de cloud_inbox e
-- cloud_aggregate_state (cloud_stub/app.py), mais a geração do banco (F5: ausente = 0, a 11b usa) e a
-- rede de segurança do número do lançamento. Reverso: migrations_reverso/0001_reverso.sql.
CREATE TABLE IF NOT EXISTS receptor_inbox (
  event_id          uuid PRIMARY KEY,
  idempotency_key   text NOT NULL UNIQUE,
  node_id           uuid,
  codigo_numeracao  text,
  geracao           int NOT NULL DEFAULT 0,
  group_id          uuid,
  company_id        uuid NOT NULL,
  event_type        text NOT NULL,
  schema_version    int NOT NULL,
  aggregate_type    text NOT NULL,
  aggregate_id      uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc               text NOT NULL,
  payload           jsonb NOT NULL,
  status            text NOT NULL CHECK (status IN ('applied', 'skipped_stale')),
  received_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS receptor_inbox_company ON receptor_inbox (company_id, received_at);

CREATE TABLE IF NOT EXISTS receptor_aggregate_state (
  aggregate_type text NOT NULL,
  aggregate_id   uuid NOT NULL,
  company_id     uuid NOT NULL,
  geracao        int NOT NULL DEFAULT 0,
  last_version   bigint NOT NULL,
  last_event_id  uuid NOT NULL,
  payload        jsonb NOT NULL,
  PRIMARY KEY (aggregate_type, aggregate_id)
);
-- última garantia: um nome de lançamento por empresa (uma linha por agregado: a mesma fatura atualizada não conflita)
CREATE UNIQUE INDEX IF NOT EXISTS receptor_movimento_nome
  ON receptor_aggregate_state (company_id, (payload->>'nome'))
  WHERE aggregate_type = 'fin.movimento' AND payload->>'nome' IS NOT NULL;

-- o primeiro nó que usa um código no grupo fica com ele
CREATE TABLE IF NOT EXISTS receptor_node_codigo (
  group_id          uuid NOT NULL,
  codigo_numeracao  text NOT NULL,
  node_id           uuid NOT NULL,
  registrado_em     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (group_id, codigo_numeracao)
);

ALTER TABLE receptor_inbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE receptor_inbox FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS receptor_inbox_empresa ON receptor_inbox;
CREATE POLICY receptor_inbox_empresa ON receptor_inbox
  USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE receptor_aggregate_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE receptor_aggregate_state FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS receptor_aggregate_state_empresa ON receptor_aggregate_state;
CREATE POLICY receptor_aggregate_state_empresa ON receptor_aggregate_state
  USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
