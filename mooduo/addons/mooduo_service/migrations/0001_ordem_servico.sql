-- Ordem de serviço: consulta, orçamento (peça e mão de obra) e recebimento pela fatura.

CREATE TABLE svc_situacao (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  codigo       text NOT NULL,
  nome         text NOT NULL,
  fase         text NOT NULL CHECK (fase IN ('aberta', 'fechada', 'cancelada')),
  cor          text,
  sequencia    integer NOT NULL DEFAULT 10,
  ativo        boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);

CREATE TABLE svc_equipamento (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  cliente_id   uuid REFERENCES core_parceiro(id),
  nome         text NOT NULL,
  modelo       text,
  serie        text,
  placa        text,
  renavam      text,
  marca        text,
  fabricante   text,
  ano          integer,
  observacao   text,
  produto_id   uuid REFERENCES core_produto(id),
  ativo        boolean NOT NULL DEFAULT true
);

CREATE TABLE svc_checklist (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  descricao    text NOT NULL,
  grupo        text,
  ativo        boolean NOT NULL DEFAULT true
);

CREATE TABLE svc_ordem (
  id                      uuid PRIMARY KEY,
  company_id              uuid NOT NULL REFERENCES core_company(id),
  nome                    text,
  parceiro_id             uuid REFERENCES core_parceiro(id),
  cliente_nome            text,
  endereco                text,
  funcionario_id          uuid REFERENCES core_parceiro(id),
  tipo                    text NOT NULL DEFAULT 'servico' CHECK (tipo IN ('servico', 'orcamento', 'garantia')),
  estado                  text NOT NULL DEFAULT 'aberta' CHECK (estado IN ('aberta', 'fechada', 'cancelada')),
  situacao_id             uuid REFERENCES svc_situacao(id),
  data_situacao           date,
  data_entrada            date,
  previsao_entrega        date,
  local_servico           text,
  numero_industria        text,
  servico_campo           boolean NOT NULL DEFAULT false,
  nf_numero               text,
  nf_emissao              date,
  defeito                 text,
  equipamento_id          uuid REFERENCES svc_equipamento(id),
  equipamento             text,
  marca                   text,
  fabricante              text,
  revenda                 text,
  numero_serie            text,
  dados_adicionais        text,
  ano                     integer,
  modelo                  text,
  placa                   text,
  renavam                 text,
  selo                    text,
  inmetro                 text,
  quilometragem           integer,
  horas                   numeric(16,4),
  tempo_gasto             text,
  laudo                   text,
  desconto_peca           numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_peca >= 0 AND desconto_peca <= 100),
  desconto_servico        numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_servico >= 0 AND desconto_servico <= 100),
  observacao_pecas        text,
  observacao              text,
  forma_pagamento_id      uuid REFERENCES pgto_forma(id),
  condicao_id             uuid REFERENCES pgto_condicao(id),
  valor_entrada           numeric(14,2) NOT NULL DEFAULT 0,
  recado_caixa            text,
  venda_id                uuid REFERENCES venda_pedido(id),
  movimento_id            uuid REFERENCES fin_movimento(id),
  tem_peca                boolean NOT NULL DEFAULT false,
  tem_servico             boolean NOT NULL DEFAULT false,
  orcamento_enviado       boolean NOT NULL DEFAULT false,
  estoque_baixado         boolean NOT NULL DEFAULT false,
  equipamento_inativado   boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX svc_ordem_nome ON svc_ordem (company_id, nome) WHERE nome IS NOT NULL;
CREATE INDEX svc_ordem_consulta ON svc_ordem (company_id, estado, data_entrada);

CREATE TABLE svc_item (
  id                    uuid PRIMARY KEY,
  company_id            uuid NOT NULL REFERENCES core_company(id),
  ordem_id              uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  sequencia             integer NOT NULL DEFAULT 10,
  tipo                  text NOT NULL DEFAULT 'peca' CHECK (tipo IN ('peca', 'servico')),
  produto_id            uuid REFERENCES core_produto(id),
  codigo                text,
  descricao             text,
  quantidade            numeric(16,4) NOT NULL DEFAULT 0,
  preco_unitario        numeric(18,6) NOT NULL DEFAULT 0,
  desconto              numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto >= 0 AND desconto <= 100),
  subtotal              numeric(16,2) NOT NULL DEFAULT 0,
  localizacao           text,
  comissao_percentual   numeric(8,4) NOT NULL DEFAULT 0 CHECK (comissao_percentual >= 0 AND comissao_percentual <= 100),
  comissao_valor        numeric(16,2) NOT NULL DEFAULT 0,
  conta_id              uuid REFERENCES fin_conta(id)
);

CREATE TABLE svc_ordem_check (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  ordem_id       uuid NOT NULL REFERENCES svc_ordem(id) ON DELETE CASCADE,
  checklist_id   uuid REFERENCES svc_checklist(id),
  descricao      text NOT NULL,
  grupo          text,
  feito          boolean NOT NULL DEFAULT false
);
