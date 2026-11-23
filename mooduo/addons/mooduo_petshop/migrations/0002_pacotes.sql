-- Pacotes de banho e tosa: o modelo (sessões, validade, preço), a venda ao pet e o uso por OS fechada.
CREATE TABLE petshop_pacote (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text NOT NULL,
  sessoes         integer NOT NULL CHECK (sessoes > 0),
  validade_dias   integer NOT NULL DEFAULT 90 CHECK (validade_dias > 0),
  preco           numeric(16,4) NOT NULL DEFAULT 0 CHECK (preco >= 0),
  observacao      text,
  ativo           boolean NOT NULL DEFAULT true,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE petshop_pacote_venda (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  pacote_id       uuid NOT NULL REFERENCES petshop_pacote(id),
  ativo_id        uuid NOT NULL REFERENCES svc_ativo(id) ON DELETE CASCADE,
  vendido_em      date NOT NULL DEFAULT current_date,
  validade_ate    date NOT NULL,
  sessoes         integer NOT NULL CHECK (sessoes > 0),
  preco           numeric(16,4) NOT NULL DEFAULT 0,
  observacao      text,
  origin_node_id  uuid,
  version         bigint NOT NULL DEFAULT 1,
  hlc             text NOT NULL DEFAULT '',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX petshop_pacote_venda_ativo ON petshop_pacote_venda (ativo_id);

-- Uso: uma linha por OS fechada. A OS é única, então a mesma OS nunca desconta duas vezes.
CREATE TABLE petshop_pacote_uso (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  venda_id    uuid NOT NULL REFERENCES petshop_pacote_venda(id) ON DELETE CASCADE,
  ordem_id    uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  usado_em    date NOT NULL DEFAULT current_date,
  UNIQUE (ordem_id)
);
CREATE INDEX petshop_pacote_uso_venda ON petshop_pacote_uso (venda_id);
