-- Pet shop: vacinas do animal. O peso e a foto ficam como campos do ativo (svc_ativo) acrescentados pelo módulo.
CREATE TABLE petshop_vacina (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ativo_id    uuid NOT NULL REFERENCES svc_ativo(id) ON DELETE CASCADE,
  nome        text NOT NULL,
  aplicada_em date,
  proxima_em  date,
  lote        text,
  observacao  text,
  ativo       boolean NOT NULL DEFAULT true,
  origin_node_id uuid,
  version     bigint NOT NULL DEFAULT 1,
  hlc         text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX petshop_vacina_ativo ON petshop_vacina (ativo_id);
ALTER TABLE svc_ativo ADD COLUMN IF NOT EXISTS peso_kg numeric(7,3);
ALTER TABLE svc_ativo ADD COLUMN IF NOT EXISTS foto bytea;
