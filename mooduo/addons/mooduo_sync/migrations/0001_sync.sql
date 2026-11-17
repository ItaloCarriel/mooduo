-- mooduo_sync 0.1.0 — outbox/inbox do nó (seção C.4 §5 e §6 do documento)

-- Empresas que este nó opera (assinatura junto à nuvem)
CREATE TABLE sync_node_company (
  node_id    uuid NOT NULL REFERENCES core_node(id),
  company_id uuid NOT NULL REFERENCES core_company(id),
  PRIMARY KEY (node_id, company_id)
);

-- Outbox: gravada na MESMA transação do documento
CREATE TABLE sync_outbox (
  seq               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event_id          uuid NOT NULL UNIQUE,
  idempotency_key   text NOT NULL UNIQUE,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  event_type        text NOT NULL,
  schema_version    int  NOT NULL,
  aggregate_type    text NOT NULL,
  aggregate_id      uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc               text NOT NULL,
  payload           jsonb NOT NULL,
  payload_sha256    bytea NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  status            text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','sending','acked','rejected','dead')),
  attempts          int NOT NULL DEFAULT 0,
  next_attempt_at   timestamptz NOT NULL DEFAULT now(),
  last_error        text,
  acked_at          timestamptz
);
CREATE INDEX sync_outbox_pending ON sync_outbox (next_attempt_at, seq) WHERE status = 'pending';
CREATE INDEX sync_outbox_company ON sync_outbox (company_id, seq);

ALTER TABLE sync_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE sync_outbox FORCE ROW LEVEL SECURITY;
CREATE POLICY sync_outbox_company ON sync_outbox
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

-- Inbox: deduplicação na entrada (nuvem → nó). Aplicador ainda não implementado.
CREATE TABLE sync_inbox (
  event_id          uuid PRIMARY KEY,
  idempotency_key   text NOT NULL UNIQUE,
  source_node_id    uuid,
  company_id        uuid,
  event_type        text NOT NULL,
  schema_version    int NOT NULL,
  aggregate_id      uuid NOT NULL,
  aggregate_version bigint NOT NULL,
  hlc               text NOT NULL,
  payload           jsonb NOT NULL,
  received_at       timestamptz NOT NULL DEFAULT now(),
  applied_at        timestamptz,
  status            text NOT NULL DEFAULT 'received'
                    CHECK (status IN ('received','applied','skipped_stale','conflict','error')),
  error             text
);
ALTER TABLE sync_inbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE sync_inbox FORCE ROW LEVEL SECURITY;
CREATE POLICY sync_inbox_company ON sync_inbox
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
