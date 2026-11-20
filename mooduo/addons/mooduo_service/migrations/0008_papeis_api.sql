-- Incremento 5: papéis do serviço (atendente, técnico, gerente), tokens da API do técnico e idempotência das escritas.

CREATE TABLE svc_papel (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  user_id     uuid NOT NULL REFERENCES core_user(id),
  papel       text NOT NULL DEFAULT 'atendente' CHECK (papel IN ('atendente', 'tecnico', 'gerente')),
  tecnico_id  uuid REFERENCES core_parceiro(id),
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, user_id)
);

-- Tabelas da API: sem company_id de propósito (a consulta do token acontece antes de saber a empresa).
CREATE TABLE svc_token (
  id          uuid PRIMARY KEY,
  user_id     uuid NOT NULL REFERENCES core_user(id) ON DELETE CASCADE,
  empresa_id  uuid NOT NULL REFERENCES core_company(id),
  token_hash  text NOT NULL UNIQUE,
  dispositivo text,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  expira_em   timestamptz NOT NULL,
  ultimo_uso  timestamptz,
  revogado_em timestamptz
);

CREATE INDEX svc_token_user ON svc_token (user_id);

CREATE TABLE svc_idempotencia (
  token_id    uuid NOT NULL REFERENCES svc_token(id) ON DELETE CASCADE,
  chave       text NOT NULL,
  status      integer NOT NULL,
  resposta    jsonb NOT NULL,
  criada_em   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (token_id, chave)
);
