-- Carrinho: controle de entregas (venda) e recebimentos (compra) pelos setores. Não tem ligação com a contabilidade.
CREATE TABLE ped_carrinho (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  nome         text,
  tipo         text NOT NULL CHECK (tipo IN ('entrega', 'recebimento')),
  estado       text NOT NULL DEFAULT 'pendente' CHECK (estado IN ('pendente', 'parcial', 'concluido', 'cancelado')),
  parceiro_id  uuid REFERENCES core_parceiro(id),
  venda_id     uuid REFERENCES venda_pedido(id) ON DELETE SET NULL,
  compra_id    uuid REFERENCES compra_pedido(id) ON DELETE SET NULL,
  data         date,
  observacao   text
);
CREATE INDEX ped_carrinho_venda ON ped_carrinho (venda_id);
CREATE INDEX ped_carrinho_compra ON ped_carrinho (compra_id);
ALTER TABLE ped_carrinho ENABLE ROW LEVEL SECURITY;
ALTER TABLE ped_carrinho FORCE ROW LEVEL SECURITY;
CREATE POLICY ped_carrinho_empresa ON ped_carrinho USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE ped_carrinho_item (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  carrinho_id       uuid NOT NULL REFERENCES ped_carrinho(id) ON DELETE CASCADE,
  sequencia         integer NOT NULL DEFAULT 10,
  produto_id        uuid REFERENCES core_produto(id),
  descricao         text,
  quantidade        numeric(16,4) NOT NULL DEFAULT 0,
  quantidade_feita  numeric(16,4) NOT NULL DEFAULT 0 CHECK (quantidade_feita >= 0),
  pendente          numeric(16,4) NOT NULL DEFAULT 0
);
CREATE INDEX ped_carrinho_item_carrinho ON ped_carrinho_item (carrinho_id);
ALTER TABLE ped_carrinho_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE ped_carrinho_item FORCE ROW LEVEL SECURITY;
CREATE POLICY ped_carrinho_item_empresa ON ped_carrinho_item USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
