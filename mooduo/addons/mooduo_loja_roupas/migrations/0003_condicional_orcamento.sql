-- mooduo_loja_roupas 0.3.0 — condicional (peças com a cliente para experimentar) e orçamento.
-- Condicional não mexe no livro de estoque: a peça segue no saldo da empresa e só deixa de contar como disponível
-- para venda enquanto a item estiver "aberta" (ver vendas.reservado). Devolver libera; converter vira venda do PDV.
-- Orçamento não reserva estoque; ao virar venda, passa pelo PDV como qualquer venda.

CREATE TABLE loja_condicional (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  numero           text NOT NULL,
  cliente_id       uuid NOT NULL REFERENCES core_parceiro(id),
  data_saida       date NOT NULL,
  prazo            date NOT NULL,
  situacao         text NOT NULL DEFAULT 'aberta' CHECK (situacao IN ('aberta', 'encerrada')),
  observacao       text,
  encerrada_em     timestamptz,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE UNIQUE INDEX loja_condicional_numero ON loja_condicional (company_id, numero);
CREATE INDEX loja_condicional_prazo ON loja_condicional (company_id, prazo);
ALTER TABLE loja_condicional ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_condicional FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_condicional_company ON loja_condicional
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

-- Peças da condicional (linhas do cabeçalho, viajam no evento dele).
CREATE TABLE loja_condicional_item (
  id               uuid PRIMARY KEY,
  condicional_id   uuid NOT NULL REFERENCES loja_condicional(id) ON DELETE CASCADE,
  produto_id       uuid NOT NULL REFERENCES core_produto(id),
  descricao        text NOT NULL,
  quantidade       numeric(14,3) NOT NULL CHECK (quantidade > 0),
  preco            numeric(14,2) NOT NULL DEFAULT 0,
  situacao         text NOT NULL DEFAULT 'aberta' CHECK (situacao IN ('aberta', 'devolvida', 'vendida')),
  venda_id         uuid REFERENCES pos_venda(id),              -- venda do PDV em que a peça foi colocada
  baixa_em         timestamptz
);
CREATE INDEX loja_condicional_item_cond ON loja_condicional_item (condicional_id);
CREATE INDEX loja_condicional_item_produto ON loja_condicional_item (produto_id) WHERE situacao = 'aberta';
ALTER TABLE loja_condicional_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_condicional_item FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_condicional_item_cabecalho ON loja_condicional_item
  USING (EXISTS (SELECT 1 FROM loja_condicional c WHERE c.id = loja_condicional_item.condicional_id))
  WITH CHECK (EXISTS (SELECT 1 FROM loja_condicional c WHERE c.id = loja_condicional_item.condicional_id));

-- Orçamento: proposta de preço para a cliente. A validade vence sozinha (o status "expirado" é calculado na tela).
CREATE TABLE loja_orcamento (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  numero           text NOT NULL,
  cliente_id       uuid REFERENCES core_parceiro(id),
  situacao         text NOT NULL DEFAULT 'rascunho'
                   CHECK (situacao IN ('rascunho', 'enviado', 'aprovado', 'recusado', 'convertido')),
  validade         date NOT NULL,
  enviado_em       timestamptz,
  decidido_em      timestamptz,
  motivo_recusa    text,
  venda_id         uuid REFERENCES pos_venda(id),
  observacao       text,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  deleted_at       timestamptz
);
CREATE UNIQUE INDEX loja_orcamento_numero ON loja_orcamento (company_id, numero);
CREATE INDEX loja_orcamento_validade ON loja_orcamento (company_id, validade);
ALTER TABLE loja_orcamento ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_orcamento FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_orcamento_company ON loja_orcamento
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE loja_orcamento_item (
  id               uuid PRIMARY KEY,
  orcamento_id     uuid NOT NULL REFERENCES loja_orcamento(id) ON DELETE CASCADE,
  produto_id       uuid NOT NULL REFERENCES core_produto(id),
  descricao        text NOT NULL,
  quantidade       numeric(14,3) NOT NULL CHECK (quantidade > 0),
  preco            numeric(14,2) NOT NULL DEFAULT 0
);
CREATE INDEX loja_orcamento_item_orc ON loja_orcamento_item (orcamento_id);
ALTER TABLE loja_orcamento_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE loja_orcamento_item FORCE ROW LEVEL SECURITY;
CREATE POLICY loja_orcamento_item_cabecalho ON loja_orcamento_item
  USING (EXISTS (SELECT 1 FROM loja_orcamento o WHERE o.id = loja_orcamento_item.orcamento_id))
  WITH CHECK (EXISTS (SELECT 1 FROM loja_orcamento o WHERE o.id = loja_orcamento_item.orcamento_id));
