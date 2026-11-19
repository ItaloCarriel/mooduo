-- mooduo_fatura 0.1.0 — fatura (account.move), linhas e pedidos de venda e compra.
-- Tudo por empresa. A compra da nota de entrada aponta para cá; o vínculo inverso fica na entrada.

CREATE TABLE fin_diario (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  codigo           text NOT NULL,
  nome             text NOT NULL,
  tipo             text NOT NULL CHECK (tipo IN ('venda', 'compra', 'geral', 'caixa', 'banco')),
  conta_padrao_id  uuid REFERENCES fin_conta(id),
  UNIQUE (company_id, codigo)
);

CREATE TABLE venda_pedido (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  nome         text,
  parceiro_id  uuid REFERENCES core_parceiro(id),
  data         date,
  ref          text,
  estado       text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'confirmado', 'faturado', 'cancelado'))
);
CREATE UNIQUE INDEX venda_pedido_nome ON venda_pedido (company_id, nome) WHERE nome IS NOT NULL;

CREATE TABLE venda_item (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  pedido_id       uuid NOT NULL REFERENCES venda_pedido(id) ON DELETE CASCADE,
  sequencia       integer NOT NULL DEFAULT 10,
  produto_id      uuid REFERENCES core_produto(id),
  descricao       text,
  quantidade      numeric(16,4) NOT NULL DEFAULT 0,
  preco_unitario  numeric(18,6) NOT NULL DEFAULT 0,
  desconto        numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto >= 0 AND desconto <= 100),
  conta_id        uuid REFERENCES fin_conta(id)
);

CREATE TABLE compra_pedido (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  nome             text,
  parceiro_id      uuid REFERENCES core_parceiro(id),
  data             date,
  ref              text,
  origem           text,
  chave            text,
  nota_entrada_id  uuid,
  estado           text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'confirmado', 'faturado', 'cancelado'))
);
CREATE UNIQUE INDEX compra_pedido_nome ON compra_pedido (company_id, nome) WHERE nome IS NOT NULL;
CREATE UNIQUE INDEX compra_pedido_nota ON compra_pedido (company_id, nota_entrada_id)
  WHERE nota_entrada_id IS NOT NULL AND estado <> 'cancelado';

CREATE TABLE compra_item (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  pedido_id        uuid NOT NULL REFERENCES compra_pedido(id) ON DELETE CASCADE,
  sequencia        integer NOT NULL DEFAULT 10,
  produto_id       uuid REFERENCES core_produto(id),
  descricao        text,
  quantidade       numeric(16,4) NOT NULL DEFAULT 0,
  preco_unitario   numeric(18,6) NOT NULL DEFAULT 0,
  desconto         numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto >= 0 AND desconto <= 100),
  conta_id         uuid REFERENCES fin_conta(id),
  entrada_item_id  uuid
);

CREATE TABLE fin_movimento (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  nome              text,
  tipo              text NOT NULL DEFAULT 'lancamento' CHECK (tipo IN (
                      'lancamento', 'venda', 'compra', 'devolucao_venda', 'devolucao_compra')),
  estado            text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'lancado', 'cancelado')),
  diario_id         uuid REFERENCES fin_diario(id),
  parceiro_id       uuid REFERENCES core_parceiro(id),
  data              date,
  data_vencimento   date,
  ref               text,
  origem            text,
  narracao          text,
  valor_total       numeric(16,2) NOT NULL DEFAULT 0,
  venda_id          uuid REFERENCES venda_pedido(id),
  compra_id         uuid REFERENCES compra_pedido(id),
  estorno_de        uuid REFERENCES fin_movimento(id),
  estornado         boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX fin_movimento_nome ON fin_movimento (company_id, nome) WHERE nome IS NOT NULL;
CREATE INDEX fin_movimento_compra ON fin_movimento (compra_id);
CREATE INDEX fin_movimento_venda ON fin_movimento (venda_id);
-- uma fatura em aberto por pedido; o estorno é outro documento
CREATE UNIQUE INDEX fin_movimento_compra_aberta ON fin_movimento (company_id, compra_id)
  WHERE compra_id IS NOT NULL AND estado <> 'cancelado' AND estornado = false AND estorno_de IS NULL;
CREATE UNIQUE INDEX fin_movimento_venda_aberta ON fin_movimento (company_id, venda_id)
  WHERE venda_id IS NOT NULL AND estado <> 'cancelado' AND estornado = false AND estorno_de IS NULL;

CREATE TABLE fin_movimento_linha (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  movimento_id     uuid NOT NULL REFERENCES fin_movimento(id) ON DELETE CASCADE,
  sequencia        integer NOT NULL DEFAULT 10,
  tipo_linha       text NOT NULL DEFAULT 'produto' CHECK (tipo_linha IN (
                     'produto', 'contrapartida', 'imposto', 'custo', 'lancamento', 'secao', 'nota')),
  conta_id         uuid REFERENCES fin_conta(id),
  parceiro_id      uuid REFERENCES core_parceiro(id),
  nome             text,
  produto_id       uuid REFERENCES core_produto(id),
  quantidade       numeric(16,4) NOT NULL DEFAULT 0,
  preco_unitario   numeric(18,6) NOT NULL DEFAULT 0,
  desconto         numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto >= 0 AND desconto <= 100),
  debito           numeric(16,2) NOT NULL DEFAULT 0 CHECK (debito >= 0),
  credito          numeric(16,2) NOT NULL DEFAULT 0 CHECK (credito >= 0),
  vencimento       date,
  data             date,
  venda_item_id    uuid REFERENCES venda_item(id),
  compra_item_id   uuid REFERENCES compra_item(id),
  CHECK (debito = 0 OR credito = 0)
);
CREATE INDEX fin_movimento_linha_mov ON fin_movimento_linha (movimento_id);
CREATE INDEX fin_movimento_linha_conta ON fin_movimento_linha (conta_id);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fin_diario', 'venda_pedido', 'venda_item', 'compra_pedido', 'compra_item',
                           'fin_movimento', 'fin_movimento_linha'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
