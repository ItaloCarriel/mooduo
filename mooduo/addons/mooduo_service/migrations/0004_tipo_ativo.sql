-- Serviços genéricos: tipo de atendimento (perfil do negócio), ativo do cliente com atributos configuráveis.

CREATE TABLE svc_ativo_tipo (
  id                   uuid PRIMARY KEY,
  company_id           uuid NOT NULL REFERENCES core_company(id),
  codigo               text NOT NULL,
  nome                 text NOT NULL,
  identificador_rotulo text,
  ativo                boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);

CREATE TABLE svc_ativo_atributo (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  tipo_id     uuid NOT NULL REFERENCES svc_ativo_tipo(id) ON DELETE CASCADE,
  sequencia   integer NOT NULL DEFAULT 10,
  chave       text NOT NULL,
  rotulo      text NOT NULL,
  tipo        text NOT NULL DEFAULT 'texto' CHECK (tipo IN ('texto', 'numero', 'data', 'selecao', 'sim_nao')),
  obrigatorio boolean NOT NULL DEFAULT false,
  opcoes      text,
  UNIQUE (tipo_id, chave)
);

CREATE TABLE svc_ativo (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  cliente_id    uuid REFERENCES core_parceiro(id),
  tipo_id       uuid REFERENCES svc_ativo_tipo(id),
  nome          text NOT NULL,
  identificador text,
  marca         text,
  modelo        text,
  ano           integer,
  observacao    text,
  atributos     jsonb NOT NULL DEFAULT '{}'::jsonb,
  ativo         boolean NOT NULL DEFAULT true
);

CREATE INDEX svc_ativo_identificador ON svc_ativo (company_id, identificador);

CREATE TABLE svc_tipo (
  id                     uuid PRIMARY KEY,
  company_id             uuid NOT NULL REFERENCES core_company(id),
  codigo                 text NOT NULL,
  nome                   text NOT NULL,
  ativo                  boolean NOT NULL DEFAULT true,
  tipo_ativo_id          uuid REFERENCES svc_ativo_tipo(id),
  exige_ativo            boolean NOT NULL DEFAULT false,
  exige_checklist        boolean NOT NULL DEFAULT false,
  exige_aprovacao        boolean NOT NULL DEFAULT false,
  validade_orcamento_dias integer,
  baixa_estoque          boolean NOT NULL DEFAULT true,
  usa_comissao           boolean NOT NULL DEFAULT true,
  prazo_dias             integer,
  UNIQUE (company_id, codigo)
);

ALTER TABLE svc_ordem
  ADD COLUMN tipo_id  uuid REFERENCES svc_tipo(id),
  ADD COLUMN ativo_id uuid REFERENCES svc_ativo(id),
  ADD COLUMN atributos jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE svc_ordem DROP CONSTRAINT IF EXISTS svc_ordem_atende_check;
ALTER TABLE svc_ordem ADD CONSTRAINT svc_ordem_atende_check CHECK (atende IN ('veiculo', 'equipamento', 'ativo', 'nenhum'));
