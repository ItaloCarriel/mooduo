-- Incremento 4: vários técnicos por OS, apontamento de horas, anexos e assinatura.

ALTER TABLE svc_tipo
  ADD COLUMN multi_tecnico     boolean NOT NULL DEFAULT false,
  ADD COLUMN usa_apontamento   boolean NOT NULL DEFAULT false,
  ADD COLUMN exige_assinatura  boolean NOT NULL DEFAULT false,
  ADD COLUMN exige_anexo       boolean NOT NULL DEFAULT false;

CREATE TABLE svc_ordem_tecnico (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  tecnico_id  uuid NOT NULL REFERENCES core_parceiro(id),
  UNIQUE (ordem_id, tecnico_id)
);

CREATE TABLE svc_apontamento (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  tecnico_id  uuid REFERENCES core_parceiro(id),
  inicio      timestamptz NOT NULL,
  fim         timestamptz,
  minutos     integer,
  observacao  text,
  CHECK (fim IS NULL OR fim > inicio)
);

CREATE INDEX svc_apontamento_ordem ON svc_apontamento (ordem_id);
CREATE UNIQUE INDEX svc_apontamento_aberto ON svc_apontamento (tecnico_id) WHERE fim IS NULL AND tecnico_id IS NOT NULL;

CREATE TABLE svc_anexo (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  tipo        text NOT NULL DEFAULT 'foto' CHECK (tipo IN ('foto', 'documento', 'assinatura')),
  nome        text,
  legenda     text,
  mime        text,
  arquivo     bytea NOT NULL,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  usuario     text
);

CREATE INDEX svc_anexo_ordem ON svc_anexo (ordem_id, criado_em);
