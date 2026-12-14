-- mooduo_entregas 0.4.0 — melhorias do fechamento e da área do cliente:
-- retirada na loja, frete grátis por faixa, janelas de entrega, cupom de
-- desconto e avaliação por item. Tudo por empresa; cupom e método só
-- administradores configuram (regra no modelo).

ALTER TABLE entrega_metodo
  ADD COLUMN IF NOT EXISTS permite_retirada boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS endereco_retirada text,
  ADD COLUMN IF NOT EXISTS frete_gratis_acima numeric(16,2)
    CHECK (frete_gratis_acima IS NULL OR frete_gratis_acima >= 0);

CREATE TABLE IF NOT EXISTS entrega_metodo_janela (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  metodo_id   uuid NOT NULL REFERENCES entrega_metodo(id) ON DELETE CASCADE,
  rotulo      text,
  hora_inicio text NOT NULL,
  hora_fim    text NOT NULL,
  sequencia   integer NOT NULL DEFAULT 10,
  ativo       boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS entrega_metodo_janela_metodo
  ON entrega_metodo_janela (metodo_id, ativo, sequencia);

CREATE TABLE IF NOT EXISTS entrega_cupom (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  codigo         text NOT NULL,
  descricao      text,
  tipo           text NOT NULL DEFAULT 'percentual'
                   CHECK (tipo IN ('percentual', 'valor')),
  valor          numeric(16,2) NOT NULL DEFAULT 0 CHECK (valor >= 0),
  valor_minimo   numeric(16,2) NOT NULL DEFAULT 0 CHECK (valor_minimo >= 0),
  validade_inicio date,
  validade_fim    date,
  limite_usos    integer NOT NULL DEFAULT 0 CHECK (limite_usos >= 0),
  ativo          boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);
CREATE INDEX IF NOT EXISTS entrega_cupom_empresa
  ON entrega_cupom (company_id, ativo, codigo);

CREATE TABLE IF NOT EXISTS entrega_avaliacao_item (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  parceiro_id uuid NOT NULL REFERENCES core_parceiro(id),
  pedido_id   uuid NOT NULL REFERENCES venda_pedido(id),
  item_id     uuid NOT NULL REFERENCES venda_item(id),
  produto_id  uuid REFERENCES core_produto(id),
  nota        integer NOT NULL CHECK (nota BETWEEN 1 AND 5),
  comentario  text,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, parceiro_id, item_id)
);
CREATE INDEX IF NOT EXISTS entrega_avaliacao_item_parceiro
  ON entrega_avaliacao_item (company_id, parceiro_id, criado_em DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'entrega_metodo_janela', 'entrega_cupom', 'entrega_avaliacao_item'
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
