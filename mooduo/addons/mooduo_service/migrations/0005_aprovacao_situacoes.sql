-- Incremento 2: situações por tipo de atendimento, transições permitidas, aprovação do orçamento e linha do tempo.

ALTER TABLE svc_situacao
  ADD COLUMN tipo_id           uuid REFERENCES svc_tipo(id),
  ADD COLUMN aguarda_aprovacao boolean NOT NULL DEFAULT false,
  ADD COLUMN ao_aprovar        boolean NOT NULL DEFAULT false,
  ADD COLUMN ao_recusar        boolean NOT NULL DEFAULT false;

CREATE TABLE svc_transicao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  origem_id   uuid NOT NULL REFERENCES svc_situacao(id) ON DELETE CASCADE,
  destino_id  uuid NOT NULL REFERENCES svc_situacao(id) ON DELETE CASCADE,
  UNIQUE (origem_id, destino_id)
);

CREATE TABLE svc_aprovacao (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  ordem_id       uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  token          text NOT NULL UNIQUE,
  estado         text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'aprovado', 'recusado', 'cancelado')),
  criada_em      timestamptz NOT NULL DEFAULT now(),
  validade       date,
  total          numeric(18, 2),
  respondido_em  timestamptz,
  resposta_nome  text,
  resposta_obs   text
);

CREATE INDEX svc_aprovacao_ordem ON svc_aprovacao (ordem_id);

CREATE TABLE svc_evento (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  quando      timestamptz NOT NULL DEFAULT now(),
  tipo        text NOT NULL,
  descricao   text NOT NULL,
  usuario     text
);

CREATE INDEX svc_evento_ordem ON svc_evento (ordem_id, quando);
