-- mooduo_entregas 0.3.0 — entrega padrão do portal por cidade/bairro e área do cliente.
-- Valores por localidade, endereços salvos, preferência de pagamento (sem dado
-- sensível; não é cofre de cartão) e avaliação pós-entrega. Tudo por empresa.

CREATE TABLE IF NOT EXISTS entrega_metodo (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL DEFAULT 'Entrega padrão',
  padrao      boolean NOT NULL DEFAULT true,
  prazo       text,
  observacao  text,
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS entrega_metodo_empresa ON entrega_metodo (company_id, ativo, padrao);

CREATE TABLE IF NOT EXISTS entrega_metodo_local (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  metodo_id   uuid NOT NULL REFERENCES entrega_metodo(id) ON DELETE CASCADE,
  cidade      text NOT NULL,
  uf          text,
  bairro      text,
  valor       numeric(16,2) NOT NULL DEFAULT 0 CHECK (valor >= 0),
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS entrega_metodo_local_metodo ON entrega_metodo_local (metodo_id, ativo);

CREATE TABLE IF NOT EXISTS entrega_endereco_cliente (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id),
  rotulo      text NOT NULL DEFAULT 'Casa',
  cep         text,
  logradouro  text,
  numero      text,
  complemento text,
  bairro      text,
  cidade      text NOT NULL,
  uf          text,
  padrao      boolean NOT NULL DEFAULT false,
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS entrega_endereco_cliente_parceiro
  ON entrega_endereco_cliente (company_id, parceiro_id, ativo, padrao);

CREATE TABLE IF NOT EXISTS entrega_forma_pagamento_cliente (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id),
  forma_id    uuid NOT NULL REFERENCES pgto_forma(id),
  apelido     text NOT NULL,
  padrao      boolean NOT NULL DEFAULT false,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, parceiro_id, forma_id)
);
CREATE INDEX IF NOT EXISTS entrega_forma_pagamento_cliente_parceiro
  ON entrega_forma_pagamento_cliente (company_id, parceiro_id, ativo, padrao);

CREATE TABLE IF NOT EXISTS entrega_avaliacao_compra (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id),
  pedido_id   uuid NOT NULL REFERENCES venda_pedido(id),
  nota        integer NOT NULL CHECK (nota BETWEEN 1 AND 5),
  comentario  text,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, parceiro_id, pedido_id)
);
CREATE INDEX IF NOT EXISTS entrega_avaliacao_compra_parceiro
  ON entrega_avaliacao_compra (company_id, parceiro_id, criado_em DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'entrega_metodo', 'entrega_metodo_local', 'entrega_endereco_cliente',
    'entrega_forma_pagamento_cliente', 'entrega_avaliacao_compra'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
      'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;
