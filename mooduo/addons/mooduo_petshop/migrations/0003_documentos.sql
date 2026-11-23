-- Termos e documentos para o tutor, com assinatura eletrônica simples (evidências gravadas) e espaço para gov.br.
CREATE TABLE petshop_termo (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL,
  categoria       text NOT NULL DEFAULT 'termo' CHECK (categoria IN ('termo', 'consentimento', 'documento')),
  texto           text NOT NULL,
  ativo           boolean NOT NULL DEFAULT true,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE petshop_documento (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  termo_id        uuid REFERENCES petshop_termo(id) ON DELETE SET NULL,
  nome            text NOT NULL,
  parceiro_id     uuid REFERENCES core_parceiro(id) ON DELETE SET NULL,
  ativo_id        uuid REFERENCES svc_ativo(id) ON DELETE SET NULL,
  texto           text,
  hash_texto      text,
  codigo          text UNIQUE,
  estado          text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'assinado', 'cancelado')),
  criado_em       timestamptz,
  expira_em       timestamptz,
  assinado_em     timestamptz,
  assinado_nome   text,
  assinado_cpf    text,
  assinado_ip     text,
  assinado_agente text,
  assinatura_hash text,
  metodo          text DEFAULT 'simples',
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX petshop_documento_parceiro ON petshop_documento (parceiro_id);
