-- Incremento 3: agenda com recursos (box, bancada, banhista…) e agendamentos.

ALTER TABLE svc_tipo
  ADD COLUMN usa_agenda  boolean NOT NULL DEFAULT false,
  ADD COLUMN duracao_min integer;

CREATE TABLE svc_recurso (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  codigo      text NOT NULL,
  nome        text NOT NULL,
  observacao  text,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);

CREATE TABLE svc_agendamento (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  titulo      text,
  cliente_id  uuid REFERENCES core_parceiro(id),
  ativo_id    uuid REFERENCES svc_ativo(id),
  tipo_id     uuid REFERENCES svc_tipo(id),
  recurso_id  uuid REFERENCES svc_recurso(id),
  tecnico_id  uuid REFERENCES core_parceiro(id),
  inicio      timestamptz NOT NULL,
  fim         timestamptz NOT NULL,
  estado      text NOT NULL DEFAULT 'agendado' CHECK (estado IN ('agendado', 'chegou', 'concluido', 'cancelado', 'faltou')),
  ordem_id    uuid REFERENCES svc_ordem(id) ON DELETE SET NULL,
  observacao  text,
  CHECK (fim > inicio)
);

CREATE INDEX svc_agendamento_inicio ON svc_agendamento (company_id, inicio);
CREATE INDEX svc_agendamento_recurso ON svc_agendamento (recurso_id, inicio);
